import {
  HttpBackend,
  HttpClient,
  HttpHeaders,
  HttpRequest,
  HttpResponse,
} from '@angular/common/http';
import { DestroyRef, Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import {
  Observable,
  defer,
  filter,
  firstValueFrom,
  from,
  map,
  of,
  shareReplay,
  tap,
  timeout,
} from 'rxjs';

import type {
  EnvelopeAuthResponse,
  EnvelopeLogoutResponse,
  EnvelopeUserResponse,
  LoginRequest,
  RegisterRequest,
  UserResponse,
} from '../api/generated/types.gen';
import { environment } from '../../environments/environment';
import { isDefinitiveAuthFailure } from './api-error';
import { SessionStore } from './session-store';

// Restore must not block first paint forever, but a refresh that lands
// after the timeout still applies unless a login/logout superseded it.
export const RESTORE_TIMEOUT_MS = 10_000;
// Hard cap inside the cross-tab lock so one hung refresh cannot queue
// every other tab's refresh, login, and logout behind it indefinitely.
const REFRESH_TIMEOUT_MS = 20_000;
const SESSION_LOCK_NAME = 'heatscope-session';
const SESSION_CHANNEL_NAME = 'heatscope-session';

export type RefreshOutcome =
  | { status: 'refreshed'; token: string }
  | { status: 'dead' }
  | { status: 'transient'; error: unknown }
  | { status: 'stale' };

type SessionMessageType = 'logged-in' | 'logged-out';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly backend = inject(HttpBackend);
  private readonly session = inject(SessionStore);
  private readonly router = inject(Router, { optional: true });
  private readonly instanceId = crypto.randomUUID();
  private readonly channel = this.openChannel();
  private refreshInFlight: Observable<RefreshOutcome> | null = null;
  private refreshSequence = 0;

  readonly user = this.session.user;
  readonly isAuthenticated = this.session.isAuthenticated;
  readonly restoring = this.session.restoring;
  readonly restoreUnavailable = this.session.restoreUnavailable;

  constructor() {
    inject(DestroyRef).onDestroy(() => this.channel?.close());
  }

  register(payload: RegisterRequest): Observable<UserResponse> {
    return this.http
      .post<EnvelopeUserResponse>(`${environment.apiBaseUrl}/auth/register`, payload, {
        withCredentials: true,
      })
      .pipe(map((response) => response.data));
  }

  login(payload: LoginRequest): Observable<UserResponse> {
    return defer(() => {
      const epoch = this.session.beginSessionChange();
      const request = this.http.post<EnvelopeAuthResponse>(
        `${environment.apiBaseUrl}/auth/login`,
        payload,
        { withCredentials: true },
      );
      return from(this.withSessionLock(() => firstValueFrom(request))).pipe(
        tap((response) => {
          if (this.session.applyAuth(response.data, epoch)) {
            this.broadcast('logged-in');
          }
        }),
        map((response) => response.data.user),
      );
    });
  }

  restore(timeoutMs: number = RESTORE_TIMEOUT_MS): Observable<boolean> {
    const epoch = this.session.epoch();
    return this.refreshSession().pipe(
      timeout({
        first: timeoutMs,
        with: () =>
          of<RefreshOutcome>({
            status: 'transient',
            error: new Error('Session restore timed out.'),
          }),
      }),
      map((outcome) => {
        if (outcome.status === 'refreshed') {
          return true;
        }
        if (outcome.status === 'transient') {
          this.session.markRestoreUnavailable(epoch);
        }
        return this.session.isAuthenticated();
      }),
    );
  }

  refreshSession(): Observable<RefreshOutcome> {
    if (this.refreshInFlight) {
      return this.refreshInFlight;
    }
    const epoch = this.session.epoch();
    const sequence = ++this.refreshSequence;
    // shareReplay with refCount false keeps the request alive when the
    // restore timeout unsubscribes, so a late success still applies.
    const shared = defer(() => from(this.runRefresh(epoch, sequence))).pipe(
      shareReplay({ bufferSize: 1, refCount: false }),
    );
    this.refreshInFlight = shared;
    return shared;
  }

  // Failure is surfaced and the local session kept: if the POST never
  // landed, the refresh cookie is still valid and pretending to be logged
  // out would only last until the next reload.
  logout(): Observable<void> {
    return defer(() => {
      const epoch = this.session.beginSessionChange();
      return from(
        this.withSessionLock(async () => {
          try {
            await firstValueFrom(this.backendLogout());
          } catch (error) {
            // An already-invalid cookie is the goal state, not a failure.
            if (!isDefinitiveAuthFailure(error)) {
              throw error;
            }
          }
          if (this.session.clear(epoch)) {
            this.broadcast('logged-out');
          }
        }),
      );
    });
  }

  clearSession(): void {
    this.session.clear();
  }

  private async runRefresh(epoch: number, sequence: number): Promise<RefreshOutcome> {
    try {
      return await this.withSessionLock(async (): Promise<RefreshOutcome> => {
        // Re-check after waiting for the lock: a login, logout, or remote
        // logout meanwhile makes this refresh present the wrong cookie.
        if (!this.session.isCurrent(epoch)) {
          return { status: 'stale' };
        }
        try {
          const body = await firstValueFrom(
            this.backendRefresh().pipe(timeout(REFRESH_TIMEOUT_MS)),
          );
          return this.session.applyAuth(body.data, epoch)
            ? { status: 'refreshed', token: body.data.accessToken }
            : { status: 'stale' };
        } catch (error) {
          if (isDefinitiveAuthFailure(error)) {
            return this.session.clear(epoch) ? { status: 'dead' } : { status: 'stale' };
          }
          // Transient: preserve token and user; the cookie may still work.
          return this.session.isCurrent(epoch)
            ? { status: 'transient', error }
            : { status: 'stale' };
        }
      });
    } finally {
      if (this.refreshSequence === sequence) {
        this.refreshInFlight = null;
      }
    }
  }

  // The refresh cookie rotates on every use and reuse revokes the whole
  // family, so every call that can rotate or revoke it (refresh, login,
  // logout) is serialized across tabs. Without Web Locks this degrades to
  // per-tab single-flight, and two tabs refreshing at once can still trip
  // reuse detection.
  private async withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
    const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined;
    if (!locks) {
      return operation();
    }
    let started = false;
    try {
      return await locks.request(SESSION_LOCK_NAME, async () => {
        started = true;
        return operation();
      });
    } catch (error) {
      if (started) {
        throw error;
      }
      return operation();
    }
  }

  private openChannel(): BroadcastChannel | null {
    if (typeof BroadcastChannel === 'undefined') {
      return null;
    }
    try {
      const channel = new BroadcastChannel(SESSION_CHANNEL_NAME);
      channel.onmessage = (event: MessageEvent<unknown>) => {
        this.handleSessionMessage(event.data);
      };
      return channel;
    } catch {
      return null;
    }
  }

  private broadcast(type: SessionMessageType): void {
    try {
      // Only the event crosses tabs, never a token.
      this.channel?.postMessage({ type, sender: this.instanceId });
    } catch {
      // A closed channel must not fail the login/logout that succeeded.
    }
  }

  private handleSessionMessage(data: unknown): void {
    if (!isRecord(data) || data['sender'] === this.instanceId) {
      return;
    }
    if (data['type'] === 'logged-out') {
      const wasAuthenticated = this.session.isAuthenticated();
      this.session.clear();
      if (wasAuthenticated) {
        this.navigateToLogin();
      }
    } else if (data['type'] === 'logged-in') {
      // The cookie is shared, so refresh to mint this tab's own token.
      // Refresh itself never broadcasts, so this cannot loop.
      this.refreshSession().subscribe();
    }
  }

  private navigateToLogin(): void {
    if (
      !this.router ||
      this.router.url.startsWith('/login') ||
      this.router.url.startsWith('/register')
    ) {
      return;
    }
    void this.router.navigate(['/login'], { queryParams: { returnUrl: this.router.url } });
  }

  // HttpBackend bypasses interceptors, so a failed refresh or logout can
  // never re-enter the 401 handler that asked for it.
  private backendRefresh(): Observable<EnvelopeAuthResponse> {
    const request = new HttpRequest('POST', `${environment.apiBaseUrl}/auth/refresh`, null, {
      withCredentials: true,
      headers: this.requestHeaders(),
    });
    return new HttpClient(this.backend).request<EnvelopeAuthResponse>(request).pipe(
      filter((event): event is HttpResponse<EnvelopeAuthResponse> => event instanceof HttpResponse),
      map((response) => {
        if (!response.body) {
          throw new Error('Refresh response had no body.');
        }
        return response.body;
      }),
    );
  }

  private backendLogout(): Observable<void> {
    const request = new HttpRequest('POST', `${environment.apiBaseUrl}/auth/logout`, null, {
      withCredentials: true,
      headers: this.requestHeaders(),
    });
    return new HttpClient(this.backend).request<EnvelopeLogoutResponse>(request).pipe(
      filter((event) => event instanceof HttpResponse),
      map(() => undefined),
    );
  }

  private requestHeaders(): HttpHeaders {
    return new HttpHeaders({ 'X-Request-Id': crypto.randomUUID() });
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
