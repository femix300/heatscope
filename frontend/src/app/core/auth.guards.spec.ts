import { TestBed } from '@angular/core/testing';
import { Router, UrlTree } from '@angular/router';

import { authGuard, guestGuard } from './auth.guards';
import { SessionStore } from './session-store';

function setup(authenticated: boolean): { session: SessionStore; router: Router } {
  const router = {
    createUrlTree: vi.fn(
      (commands: string[], extras?: object) => ({ commands, extras }) as unknown as UrlTree,
    ),
  };
  TestBed.configureTestingModule({
    providers: [{ provide: Router, useValue: router }],
  });
  const session = TestBed.inject(SessionStore);
  if (authenticated) {
    session.applyAuth({
      accessToken: 'token',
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
    });
  } else {
    session.clear();
  }
  return { session, router: router as unknown as Router };
}

describe('auth guards', () => {
  it('redirects unauthenticated users to login with a return URL', () => {
    setup(false);
    const result = TestBed.runInInjectionContext(() =>
      authGuard({} as never, { url: '/areas' } as never),
    );
    expect(result).toEqual({
      commands: ['/login'],
      extras: { queryParams: { returnUrl: '/areas' } },
    });
  });

  it('flags a transient restore failure on the login redirect', () => {
    const { session } = setup(false);
    session.markRestoreUnavailable(session.epoch());
    const result = TestBed.runInInjectionContext(() =>
      authGuard({} as never, { url: '/areas' } as never),
    );
    expect(result).toEqual({
      commands: ['/login'],
      extras: { queryParams: { returnUrl: '/areas', session: 'unavailable' } },
    });
  });

  it('allows authenticated users through and away from guest pages', () => {
    setup(true);
    expect(
      TestBed.runInInjectionContext(() => authGuard({} as never, { url: '/areas' } as never)),
    ).toBe(true);
    expect(
      TestBed.runInInjectionContext(() => guestGuard({} as never, { url: '/login' } as never)),
    ).toEqual({ commands: ['/dashboard'], extras: undefined });
  });

  it('allows guests to reach auth pages', () => {
    setup(false);
    expect(
      TestBed.runInInjectionContext(() => guestGuard({} as never, { url: '/login' } as never)),
    ).toBe(true);
  });
});
