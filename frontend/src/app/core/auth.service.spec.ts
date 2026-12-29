import { HttpBackend, HttpEvent, HttpRequest, HttpResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { Observable, Subject, firstValueFrom, of, throwError } from 'rxjs';

import type { EnvelopeAuthResponse } from '../api/generated/types.gen';
import { AuthService } from './auth.service';
import { SessionStore } from './session-store';

const authEnvelope: EnvelopeAuthResponse = {
  success: true,
  data: {
    accessToken: 'restored-token',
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

class FakeBackend implements HttpBackend {
  requests: HttpRequest<unknown>[] = [];
  handler: (request: HttpRequest<unknown>) => Observable<HttpEvent<unknown>> = () =>
    of(new HttpResponse({ body: authEnvelope }));

  handle(request: HttpRequest<unknown>): Observable<HttpEvent<unknown>> {
    this.requests.push(request);
    return this.handler(request);
  }
}

describe('AuthService session restore', () => {
  it('restores the session from the refresh cookie response', async () => {
    const backend = new FakeBackend();
    TestBed.configureTestingModule({
      providers: [{ provide: HttpBackend, useValue: backend }],
    });
    const auth = TestBed.inject(AuthService);
    const session = TestBed.inject(SessionStore);

    await expect(firstValueFrom(auth.restore())).resolves.toBe(true);
    expect(session.accessToken()).toBe('restored-token');
    expect(session.user()?.email).toBe('ada@example.com');
    expect(backend.requests[0]?.url).toContain('/auth/refresh');
    expect(backend.requests[0]?.withCredentials).toBe(true);
  });

  it('clears the session when refresh fails', async () => {
    const backend = new FakeBackend();
    backend.handler = () => throwError(() => new Error('no cookie'));
    TestBed.configureTestingModule({
      providers: [{ provide: HttpBackend, useValue: backend }],
    });
    const auth = TestBed.inject(AuthService);
    const session = TestBed.inject(SessionStore);

    await expect(firstValueFrom(auth.restore())).resolves.toBe(false);
    expect(session.isAuthenticated()).toBe(false);
    expect(session.restoring()).toBe(false);
  });

  it('shares one in-flight refresh across concurrent callers', async () => {
    const backend = new FakeBackend();
    const response = new Subject<HttpEvent<unknown>>();
    backend.handler = () => response.asObservable();
    TestBed.configureTestingModule({
      providers: [{ provide: HttpBackend, useValue: backend }],
    });
    const auth = TestBed.inject(AuthService);

    const first = firstValueFrom(auth.refreshSession());
    const second = firstValueFrom(auth.refreshSession());
    expect(backend.requests).toHaveLength(1);
    response.next(new HttpResponse({ body: authEnvelope }));
    response.complete();
    await expect(first).resolves.toBe('restored-token');
    await expect(second).resolves.toBe('restored-token');
  });
});
