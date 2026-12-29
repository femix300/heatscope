import { Injectable, computed, signal } from '@angular/core';

import type { AuthResponse, UserResponse } from '../api/generated/types.gen';

@Injectable({ providedIn: 'root' })
export class SessionStore {
  private readonly accessTokenState = signal<string | null>(null);
  private readonly userState = signal<UserResponse | null>(null);
  private readonly restoringState = signal(true);

  readonly accessToken = this.accessTokenState.asReadonly();
  readonly user = this.userState.asReadonly();
  readonly restoring = this.restoringState.asReadonly();
  readonly isAuthenticated = computed(() => this.accessTokenState() !== null);

  applyAuth(auth: AuthResponse): void {
    this.accessTokenState.set(auth.accessToken);
    this.userState.set(auth.user);
    this.restoringState.set(false);
  }

  clear(): void {
    this.accessTokenState.set(null);
    this.userState.set(null);
    this.restoringState.set(false);
  }

  finishRestore(): void {
    this.restoringState.set(false);
  }
}
