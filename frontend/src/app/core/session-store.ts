import { Injectable, computed, signal } from '@angular/core';

import type { AuthResponse, UserResponse } from '../api/generated/types.gen';

@Injectable({ providedIn: 'root' })
export class SessionStore {
  private readonly accessTokenState = signal<string | null>(null);
  private readonly userState = signal<UserResponse | null>(null);
  private readonly restoringState = signal(true);
  private readonly restoreUnavailableState = signal(false);
  // Bumped whenever a login, logout, or definitive clear supersedes work
  // already in flight, so a late refresh cannot resurrect or wipe the
  // session that replaced the one it started for.
  private epochState = 0;

  readonly accessToken = this.accessTokenState.asReadonly();
  readonly user = this.userState.asReadonly();
  readonly restoring = this.restoringState.asReadonly();
  readonly restoreUnavailable = this.restoreUnavailableState.asReadonly();
  readonly isAuthenticated = computed(() => this.accessTokenState() !== null);

  epoch(): number {
    return this.epochState;
  }

  isCurrent(epoch: number): boolean {
    return epoch === this.epochState;
  }

  // Starts a login/logout without touching the visible session yet: work
  // captured under earlier epochs is stale from this point on.
  beginSessionChange(): number {
    this.epochState += 1;
    this.restoreUnavailableState.set(false);
    return this.epochState;
  }

  applyAuth(auth: AuthResponse, epoch?: number): boolean {
    if (epoch !== undefined && !this.isCurrent(epoch)) {
      return false;
    }
    if (epoch === undefined) {
      this.epochState += 1;
    }
    this.accessTokenState.set(auth.accessToken);
    this.userState.set(auth.user);
    this.restoringState.set(false);
    this.restoreUnavailableState.set(false);
    return true;
  }

  clear(epoch?: number): boolean {
    if (epoch !== undefined && !this.isCurrent(epoch)) {
      return false;
    }
    this.epochState += 1;
    this.accessTokenState.set(null);
    this.userState.set(null);
    this.restoringState.set(false);
    this.restoreUnavailableState.set(false);
    return true;
  }

  finishRestore(epoch?: number): void {
    if (epoch === undefined || this.isCurrent(epoch)) {
      this.restoringState.set(false);
    }
  }

  // Restore failed transiently (network, 429, 5xx, timeout): the cookie may
  // still be valid, so this is distinct from a dead session.
  markRestoreUnavailable(epoch: number): void {
    if (this.isCurrent(epoch) && !this.isAuthenticated()) {
      this.restoreUnavailableState.set(true);
      this.restoringState.set(false);
    }
  }
}
