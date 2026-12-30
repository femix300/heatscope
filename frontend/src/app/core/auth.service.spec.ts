import {
  HttpBackend,
  HttpClient,
  HttpErrorResponse,
  HttpEvent,
  HttpRequest,
  HttpResponse,
} from '@angular/common/http';
import { createEnvironmentInjector, EnvironmentInjector } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { Observable, Subject, firstValueFrom, of, throwError } from 'rxjs';

import type { EnvelopeAuthResponse } from '../api/generated/types.gen';
import { AuthService } from './auth.service';
import { SessionStore } from './session-store';

function authEnvelope(accessToken = 'restored-token'): EnvelopeAuthResponse {
  return {
    success: true,
    data: {
      accessToken,
      tokenType: 'bearer',
      expiresInSeconds: 900,
      user: {
        id: 'user-1',
        email: 'ada@example.com',
        displayName: 'Ada',
        role: 'user',
        createdAt: '2026-12-29T00:00:00Z',
        updatedAt: '2026-12-29T00:00:00Z',
      },
    },
    meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
  };
}

function httpError(status: number): HttpErrorResponse {
  return new HttpErrorResponse({
    status,
    statusText: 'Error',
    error: {
      success: false,
      error: { code: 'ERROR', message: 'Request failed.' },
      meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
    },
  });
}

class FakeBackend implements HttpBackend {
  requests: HttpRequest<unknown>[] = [];
  handler: (request: HttpRequest<unknown>) => Observable<HttpEvent<unknown>> = () =>
    of(new HttpResponse({ body: authEnvelope() }));

  handle(request: HttpRequest<unknown>): Observable<HttpEvent<unknown>> {
    this.requests.push(request);
    return this.handler(request);
  }

  requestsTo(path: string): HttpRequest<unknown>[] {
    return this.requests.filter((request) => request.url.endsWith(path));
  }
}

class FakeBroadcastChannel {
  static instances: FakeBroadcastChannel[] = [];
  onmessage: ((event: MessageEvent<unknown>) => void) | null = null;
  readonly messages: unknown[] = [];
  closed = false;

  constructor(readonly name: string) {
    FakeBroadcastChannel.instances.push(this);
  }

  postMessage(message: unknown): void {
    this.messages.push(message);
    for (const other of FakeBroadcastChannel.instances) {
      if (other !== this && other.name === this.name && !other.closed) {
        other.onmessage?.({ data: message } as MessageEvent<unknown>);
      }
    }
  }

  close(): void {
    this.closed = true;
  }
}

class FakeLockManager {
  private tail: Promise<unknown> = Promise.resolve();

  request<T>(_name: string, callback: () => Promise<T>): Promise<T> {
    const run = this.tail.then(callback, callback);
    this.tail = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }
}

const realNavigator = navigator;

function stubLocks(locks: unknown): void {
  vi.stubGlobal(
    'navigator',
    new Proxy(realNavigator, {
      get: (target, property) =>
        property === 'locks' ? locks : Reflect.get(target, property, target),
    }),
  );
}

function tick(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function setup(backend = new FakeBackend()) {
  const router = { navigate: vi.fn(() => Promise.resolve(true)), url: '/areas' };
  TestBed.configureTestingModule({
    providers: [
      { provide: HttpBackend, useValue: backend },
      { provide: Router, useValue: router },
    ],
  });
  return {
    backend,
    router,
    auth: TestBed.inject(AuthService),
    session: TestBed.inject(SessionStore),
  };
}

// A second tab: same globals (locks, channel), separate session state.
function setupTab(backend = new FakeBackend()) {
  const router = { navigate: vi.fn(() => Promise.resolve(true)), url: '/areas' };
  const injector: EnvironmentInjector = createEnvironmentInjector(
    [
      { provide: HttpBackend, useValue: backend },
      { provide: HttpClient, useFactory: () => new HttpClient(backend) },
      { provide: Router, useValue: router },
      SessionStore,
      AuthService,
    ],
    TestBed.inject(EnvironmentInjector),
  );
  return {
    backend,
    router,
    injector,
    auth: injector.get(AuthService),
    session: injector.get(SessionStore),
  };
}

describe('AuthService', () => {
  beforeEach(() => {
    FakeBroadcastChannel.instances = [];
    vi.stubGlobal('BroadcastChannel', FakeBroadcastChannel);
    stubLocks(undefined);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('restores the session from the refresh cookie response', async () => {
    const { auth, session, backend } = setup();

    await expect(firstValueFrom(auth.restore())).resolves.toBe(true);
    expect(session.accessToken()).toBe('restored-token');
    expect(session.user()?.email).toBe('ada@example.com');
    expect(session.restoreUnavailable()).toBe(false);
    expect(backend.requests[0]?.url).toContain('/auth/refresh');
    expect(backend.requests[0]?.withCredentials).toBe(true);
  });

  it.each([401, 403])('clears the session when refresh returns %s', async (status) => {
    const backend = new FakeBackend();
    backend.handler = () => throwError(() => httpError(status));
    const { auth, session } = setup(backend);
    session.applyAuth(authEnvelope().data);

    await expect(firstValueFrom(auth.refreshSession())).resolves.toEqual({ status: 'dead' });
    expect(session.isAuthenticated()).toBe(false);
    expect(session.user()).toBeNull();
    expect(session.restoreUnavailable()).toBe(false);
  });

  it.each([0, 429, 500, 503])(
    'preserves the session when refresh fails transiently with %s',
    async (status) => {
      const backend = new FakeBackend();
      backend.handler = () => throwError(() => httpError(status));
      const { auth, session } = setup(backend);
      session.applyAuth(authEnvelope('existing-token').data);

      const outcome = await firstValueFrom(auth.refreshSession());
      expect(outcome.status).toBe('transient');
      expect(session.accessToken()).toBe('existing-token');
      expect(session.user()?.email).toBe('ada@example.com');
    },
  );

  it('marks restore unavailable on transient failure instead of logging out', async () => {
    const backend = new FakeBackend();
    backend.handler = () => throwError(() => httpError(503));
    const { auth, session } = setup(backend);

    await expect(firstValueFrom(auth.restore())).resolves.toBe(false);
    expect(session.restoreUnavailable()).toBe(true);
    expect(session.restoring()).toBe(false);
    expect(session.isAuthenticated()).toBe(false);
  });

  it('shares one in-flight refresh across concurrent callers', async () => {
    const backend = new FakeBackend();
    const response = new Subject<HttpEvent<unknown>>();
    backend.handler = () => response.asObservable();
    const { auth } = setup(backend);

    const first = firstValueFrom(auth.refreshSession());
    const second = firstValueFrom(auth.refreshSession());
    await tick();
    expect(backend.requests).toHaveLength(1);
    response.next(new HttpResponse({ body: authEnvelope() }));
    response.complete();
    await expect(first).resolves.toEqual({ status: 'refreshed', token: 'restored-token' });
    await expect(second).resolves.toEqual({ status: 'refreshed', token: 'restored-token' });
  });

  it('drops a refresh that lands after logout', async () => {
    const backend = new FakeBackend();
    const refreshResponse = new Subject<HttpEvent<unknown>>();
    backend.handler = (request) =>
      request.url.endsWith('/auth/refresh')
        ? refreshResponse.asObservable()
        : of(new HttpResponse({ body: { success: true, data: {}, meta: {} } }));
    const { auth, session } = setup(backend);
    session.applyAuth(authEnvelope('existing-token').data);

    const outcome = firstValueFrom(auth.refreshSession());
    await tick();
    await firstValueFrom(auth.logout());
    expect(session.isAuthenticated()).toBe(false);

    refreshResponse.next(new HttpResponse({ body: authEnvelope() }));
    refreshResponse.complete();
    await expect(outcome).resolves.toEqual({ status: 'stale' });
    expect(session.isAuthenticated()).toBe(false);
    expect(session.user()).toBeNull();
  });

  it('does not let a stale refresh failure wipe a fresh login', async () => {
    const backend = new FakeBackend();
    const refreshResponse = new Subject<HttpEvent<unknown>>();
    backend.handler = (request) =>
      request.url.endsWith('/auth/refresh')
        ? refreshResponse.asObservable()
        : of(new HttpResponse({ body: authEnvelope('login-token') }));
    const { auth, session } = setup(backend);

    const outcome = firstValueFrom(auth.refreshSession());
    await tick();
    await firstValueFrom(auth.login({ email: 'ada@example.com', password: 'correct horse' }));
    expect(session.accessToken()).toBe('login-token');

    refreshResponse.error(httpError(401));
    await expect(outcome).resolves.toEqual({ status: 'stale' });
    expect(session.accessToken()).toBe('login-token');
    expect(session.user()?.email).toBe('ada@example.com');
  });

  it('surfaces logout failure and keeps the local session', async () => {
    const backend = new FakeBackend();
    backend.handler = () => throwError(() => httpError(503));
    const { auth, session } = setup(backend);
    session.applyAuth(authEnvelope('existing-token').data);

    await expect(firstValueFrom(auth.logout())).rejects.toMatchObject({ status: 503 });
    expect(session.accessToken()).toBe('existing-token');
    expect(session.user()?.email).toBe('ada@example.com');
    expect(FakeBroadcastChannel.instances[0]?.messages).toEqual([]);
  });

  it('clears and broadcasts on logout without sending a token', async () => {
    const backend = new FakeBackend();
    backend.handler = () => of(new HttpResponse({ body: { success: true, data: {}, meta: {} } }));
    const { auth, session } = setup(backend);
    session.applyAuth(authEnvelope('existing-token').data);

    await firstValueFrom(auth.logout());
    expect(session.isAuthenticated()).toBe(false);
    const messages = FakeBroadcastChannel.instances[0]?.messages ?? [];
    expect(messages).toEqual([{ type: 'logged-out', sender: expect.any(String) }]);
    expect(JSON.stringify(messages)).not.toContain('existing-token');
  });

  it('treats an already-invalid cookie as a completed logout', async () => {
    const backend = new FakeBackend();
    backend.handler = () => throwError(() => httpError(401));
    const { auth, session } = setup(backend);
    session.applyAuth(authEnvelope('existing-token').data);

    await expect(firstValueFrom(auth.logout())).resolves.toBeUndefined();
    expect(session.isAuthenticated()).toBe(false);
  });

  it('broadcasts login without sending a token', async () => {
    const { auth, session } = setup();

    await firstValueFrom(auth.login({ email: 'ada@example.com', password: 'correct horse' }));
    expect(session.isAuthenticated()).toBe(true);
    const messages = FakeBroadcastChannel.instances[0]?.messages ?? [];
    expect(messages).toEqual([{ type: 'logged-in', sender: expect.any(String) }]);
    expect(JSON.stringify(messages)).not.toContain('restored-token');
  });

  it('times out restore, then applies the late refresh', async () => {
    const backend = new FakeBackend();
    const response = new Subject<HttpEvent<unknown>>();
    backend.handler = () => response.asObservable();
    const { auth, session } = setup(backend);

    await expect(firstValueFrom(auth.restore(20))).resolves.toBe(false);
    expect(session.restoreUnavailable()).toBe(true);
    expect(session.restoring()).toBe(false);
    expect(session.isAuthenticated()).toBe(false);

    response.next(new HttpResponse({ body: authEnvelope() }));
    response.complete();
    await tick();
    expect(session.accessToken()).toBe('restored-token');
    expect(session.restoreUnavailable()).toBe(false);
  });

  it('does not let a late restore overwrite a login made after the timeout', async () => {
    const backend = new FakeBackend();
    const refreshResponse = new Subject<HttpEvent<unknown>>();
    backend.handler = (request) =>
      request.url.endsWith('/auth/refresh')
        ? refreshResponse.asObservable()
        : of(new HttpResponse({ body: authEnvelope('login-token') }));
    const { auth, session } = setup(backend);

    await expect(firstValueFrom(auth.restore(20))).resolves.toBe(false);
    await firstValueFrom(auth.login({ email: 'ada@example.com', password: 'correct horse' }));
    expect(session.accessToken()).toBe('login-token');

    refreshResponse.next(new HttpResponse({ body: authEnvelope() }));
    refreshResponse.complete();
    await tick();
    expect(session.accessToken()).toBe('login-token');
  });

  it('falls back to per-tab refresh when the lock request itself fails', async () => {
    stubLocks({ request: () => Promise.reject(new Error('locks unavailable')) });
    const { auth, session } = setup();

    await expect(firstValueFrom(auth.refreshSession())).resolves.toEqual({
      status: 'refreshed',
      token: 'restored-token',
    });
    expect(session.isAuthenticated()).toBe(true);
  });

  it('serializes refresh across tabs with the session lock', async () => {
    stubLocks(new FakeLockManager());
    const backendA = new FakeBackend();
    const backendB = new FakeBackend();
    const responseA = new Subject<HttpEvent<unknown>>();
    const responseB = new Subject<HttpEvent<unknown>>();
    backendA.handler = () => responseA.asObservable();
    backendB.handler = () => responseB.asObservable();
    const tabA = setupTab(backendA);
    const tabB = setupTab(backendB);

    const outcomeA = firstValueFrom(tabA.auth.refreshSession());
    const outcomeB = firstValueFrom(tabB.auth.refreshSession());
    await tick();
    expect(backendA.requestsTo('/auth/refresh')).toHaveLength(1);
    // Tab B must wait: presenting the same cookie now would trip the
    // backend reuse detection and revoke the family for both tabs.
    expect(backendB.requestsTo('/auth/refresh')).toHaveLength(0);

    responseA.next(new HttpResponse({ body: authEnvelope('token-a') }));
    responseA.complete();
    await expect(outcomeA).resolves.toEqual({ status: 'refreshed', token: 'token-a' });
    await tick();
    expect(backendB.requestsTo('/auth/refresh')).toHaveLength(1);

    responseB.next(new HttpResponse({ body: authEnvelope('token-b') }));
    responseB.complete();
    await expect(outcomeB).resolves.toEqual({ status: 'refreshed', token: 'token-b' });
    tabA.injector.destroy();
    tabB.injector.destroy();
  });

  it('skips a queued refresh after a remote logout', async () => {
    stubLocks(new FakeLockManager());
    const backendA = new FakeBackend();
    const backendB = new FakeBackend();
    const responseA = new Subject<HttpEvent<unknown>>();
    backendA.handler = () => responseA.asObservable();
    const tabA = setupTab(backendA);
    const tabB = setupTab(backendB);
    tabB.session.applyAuth(authEnvelope('token-b').data);

    const outcomeA = firstValueFrom(tabA.auth.refreshSession());
    const outcomeB = firstValueFrom(tabB.auth.refreshSession());
    await tick();
    FakeBroadcastChannel.instances[1]?.onmessage?.({
      data: { type: 'logged-out', sender: 'another-tab' },
    } as MessageEvent<unknown>);
    expect(tabB.session.isAuthenticated()).toBe(false);

    responseA.next(new HttpResponse({ body: authEnvelope('token-a') }));
    responseA.complete();
    await expect(outcomeA).resolves.toEqual({ status: 'refreshed', token: 'token-a' });
    await expect(outcomeB).resolves.toEqual({ status: 'stale' });
    expect(backendB.requestsTo('/auth/refresh')).toHaveLength(0);
    tabA.injector.destroy();
    tabB.injector.destroy();
  });

  it('syncs login to other tabs by refreshing, without a broadcast loop', async () => {
    const tabA = setupTab();
    const tabB = setupTab();

    await firstValueFrom(tabA.auth.login({ email: 'ada@example.com', password: 'correct horse' }));
    await tick();

    expect(tabB.backend.requestsTo('/auth/refresh')).toHaveLength(1);
    expect(tabB.session.isAuthenticated()).toBe(true);
    expect(FakeBroadcastChannel.instances[0]?.messages).toHaveLength(1);
    expect(FakeBroadcastChannel.instances[1]?.messages).toEqual([]);
    tabA.injector.destroy();
    tabB.injector.destroy();
  });

  it('syncs logout to other tabs and sends them to login', async () => {
    const backendA = new FakeBackend();
    backendA.handler = () => of(new HttpResponse({ body: { success: true, data: {}, meta: {} } }));
    const tabA = setupTab(backendA);
    const tabB = setupTab();
    tabA.session.applyAuth(authEnvelope('token-a').data);
    tabB.session.applyAuth(authEnvelope('token-b').data);

    await firstValueFrom(tabA.auth.logout());

    expect(tabB.session.isAuthenticated()).toBe(false);
    expect(tabB.router.navigate).toHaveBeenCalledWith(['/login'], {
      queryParams: { returnUrl: '/areas' },
    });
    expect(FakeBroadcastChannel.instances[1]?.messages).toEqual([]);
    tabA.injector.destroy();
    tabB.injector.destroy();
  });
});
