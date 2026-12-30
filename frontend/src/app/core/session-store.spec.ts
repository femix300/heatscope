import type { AuthResponse } from '../api/generated/types.gen';
import { SessionStore } from './session-store';

function auth(accessToken: string): AuthResponse {
  return {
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
  };
}

describe('SessionStore epochs', () => {
  it('rejects apply and clear from a superseded epoch', () => {
    const session = new SessionStore();
    const staleEpoch = session.epoch();
    session.beginSessionChange();
    session.applyAuth(auth('current-token'), session.epoch());

    expect(session.applyAuth(auth('stale-token'), staleEpoch)).toBe(false);
    expect(session.accessToken()).toBe('current-token');
    expect(session.clear(staleEpoch)).toBe(false);
    expect(session.accessToken()).toBe('current-token');
  });

  it('keeps the visible session while a change is in flight', () => {
    const session = new SessionStore();
    session.applyAuth(auth('existing-token'));

    session.beginSessionChange();
    expect(session.accessToken()).toBe('existing-token');
    expect(session.user()?.email).toBe('ada@example.com');
  });

  it('only marks restore unavailable for the current unauthenticated epoch', () => {
    const session = new SessionStore();
    const staleEpoch = session.epoch();
    session.beginSessionChange();

    session.markRestoreUnavailable(staleEpoch);
    expect(session.restoreUnavailable()).toBe(false);

    session.markRestoreUnavailable(session.epoch());
    expect(session.restoreUnavailable()).toBe(true);
    expect(session.restoring()).toBe(false);

    session.applyAuth(auth('token'), session.epoch());
    expect(session.restoreUnavailable()).toBe(false);
  });
});
