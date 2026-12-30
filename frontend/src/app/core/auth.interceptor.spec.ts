import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';
import { firstValueFrom, of } from 'rxjs';

import { environment } from '../../environments/environment';
import { AuthService, RefreshOutcome } from './auth.service';
import { authInterceptor } from './auth.interceptor';
import { SessionStore } from './session-store';

function setup(outcome: RefreshOutcome = { status: 'refreshed', token: 'new-token' }) {
  const auth = {
    refreshSession: vi.fn(() => of(outcome)),
    clearSession: vi.fn(),
  };
  const router = { navigate: vi.fn(() => Promise.resolve(true)), url: '/areas' };
  TestBed.configureTestingModule({
    providers: [
      provideHttpClient(withInterceptors([authInterceptor])),
      provideHttpClientTesting(),
      { provide: AuthService, useValue: auth },
      { provide: Router, useValue: router },
    ],
  });
  const session = TestBed.inject(SessionStore);
  session.applyAuth({
    accessToken: 'old-token',
    tokenType: 'bearer',
    expiresInSeconds: 900,
    user: {
      id: 'user-1',
      email: 'ada@example.com',
      displayName: null,
      role: 'user',
      createdAt: '2026-12-29T00:00:00Z',
      updatedAt: '2026-12-29T00:00:00Z',
    },
  });
  return {
    auth,
    router,
    session,
    http: TestBed.inject(HttpClient),
    controller: TestBed.inject(HttpTestingController),
  };
}

describe('authInterceptor', () => {
  afterEach(() => {
    TestBed.inject(HttpTestingController).verify();
  });

  it('attaches the bearer token, request ID, and credentials', async () => {
    const { http, controller } = setup();
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    const request = controller.expectOne(`${environment.apiBaseUrl}/areas`);
    expect(request.request.headers.get('Authorization')).toBe('Bearer old-token');
    expect(request.request.headers.get('X-Request-Id')).toBeTruthy();
    expect(request.request.withCredentials).toBe(true);
    request.flush({ ok: true });
    await expect(result).resolves.toEqual({ ok: true });
  });

  it('refreshes once and retries the original request with the new token', async () => {
    const { auth, http, controller } = setup();
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({ success: false }, { status: 401, statusText: 'Unauthorized' });
    const retry = controller.expectOne(`${environment.apiBaseUrl}/areas`);
    expect(auth.refreshSession).toHaveBeenCalledTimes(1);
    expect(retry.request.headers.get('Authorization')).toBe('Bearer new-token');
    retry.flush({ ok: true });
    await expect(result).resolves.toEqual({ ok: true });
  });

  it('does not loop when the retried request is also unauthorized', async () => {
    const { auth, http, controller } = setup();
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(auth.refreshSession).toHaveBeenCalledTimes(1);
  });

  it('never refreshes for auth endpoint failures', async () => {
    const { auth, http, controller } = setup();
    const result = firstValueFrom(
      http.post(`${environment.apiBaseUrl}/auth/login`, { email: 'a@b.co', password: 'x' }),
    );
    const request = controller.expectOne(`${environment.apiBaseUrl}/auth/login`);
    expect(request.request.headers.has('Authorization')).toBe(false);
    request.flush({}, { status: 401, statusText: 'Unauthorized' });
    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(auth.refreshSession).not.toHaveBeenCalled();
  });

  it('redirects to login when the refresh session is dead', async () => {
    const { router, http, controller } = setup({ status: 'dead' });
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(router.navigate).toHaveBeenCalledWith(['/login'], {
      queryParams: { returnUrl: '/areas' },
    });
  });

  it('keeps the session and page when refresh fails transiently', async () => {
    const { router, session, http, controller } = setup({
      status: 'transient',
      error: new Error('network down'),
    });
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(router.navigate).not.toHaveBeenCalled();
    expect(session.accessToken()).toBe('old-token');
    expect(session.user()?.email).toBe('ada@example.com');
  });

  it('retries with the newer session token when refresh was superseded', async () => {
    const { router, http, controller } = setup({ status: 'stale' });
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    const retry = controller.expectOne(`${environment.apiBaseUrl}/areas`);
    expect(retry.request.headers.get('Authorization')).toBe('Bearer old-token');
    retry.flush({ ok: true });
    await expect(result).resolves.toEqual({ ok: true });
    expect(router.navigate).not.toHaveBeenCalled();
  });

  it('redirects when refresh was superseded by a logout', async () => {
    const { router, session, http, controller } = setup({ status: 'stale' });
    session.clear();
    const result = firstValueFrom(http.get(`${environment.apiBaseUrl}/areas`));
    controller
      .expectOne(`${environment.apiBaseUrl}/areas`)
      .flush({}, { status: 401, statusText: 'Unauthorized' });
    await expect(result).rejects.toMatchObject({ status: 401 });
    expect(router.navigate).toHaveBeenCalledWith(['/login'], {
      queryParams: { returnUrl: '/areas' },
    });
  });
});
