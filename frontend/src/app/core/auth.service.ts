import {
  HttpBackend,
  HttpClient,
  HttpHeaders,
  HttpRequest,
  HttpResponse,
} from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, catchError, filter, finalize, map, of, shareReplay, tap } from 'rxjs';

import type {
  EnvelopeAuthResponse,
  EnvelopeLogoutResponse,
  EnvelopeUserResponse,
  LoginRequest,
  RegisterRequest,
  UserResponse,
} from '../api/generated/types.gen';
import { environment } from '../../environments/environment';
import { SessionStore } from './session-store';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly backend = inject(HttpBackend);
  private readonly session = inject(SessionStore);
  private refreshInFlight: Observable<string | null> | null = null;

  readonly user = this.session.user;
  readonly isAuthenticated = this.session.isAuthenticated;
  readonly restoring = this.session.restoring;

  register(payload: RegisterRequest): Observable<UserResponse> {
    return this.http
      .post<EnvelopeUserResponse>(`${environment.apiBaseUrl}/auth/register`, payload, {
        withCredentials: true,
      })
      .pipe(map((response) => response.data));
  }

  login(payload: LoginRequest): Observable<UserResponse> {
    return this.http
      .post<EnvelopeAuthResponse>(`${environment.apiBaseUrl}/auth/login`, payload, {
        withCredentials: true,
      })
      .pipe(
        tap((response) => this.session.applyAuth(response.data)),
        map((response) => response.data.user),
      );
  }

  restore(): Observable<boolean> {
    return this.refreshSession().pipe(map((token) => token !== null));
  }

  refreshSession(): Observable<string | null> {
    if (this.refreshInFlight) {
      return this.refreshInFlight;
    }
    const request = new HttpRequest('POST', `${environment.apiBaseUrl}/auth/refresh`, null, {
      withCredentials: true,
      headers: this.requestHeaders(),
    });
    // HttpBackend bypasses interceptors, so a failed refresh can never
    // re-enter the 401 handler that asked for the refresh.
    this.refreshInFlight = new HttpClient(this.backend).request<EnvelopeAuthResponse>(request).pipe(
      filter((event): event is HttpResponse<EnvelopeAuthResponse> => event instanceof HttpResponse),
      map((response) => {
        const body = response.body;
        if (!body) {
          throw new Error('Refresh response had no body.');
        }
        this.session.applyAuth(body.data);
        return body.data.accessToken;
      }),
      catchError(() => {
        this.session.clear();
        return of(null);
      }),
      finalize(() => {
        this.refreshInFlight = null;
      }),
      shareReplay({ bufferSize: 1, refCount: false }),
    );
    return this.refreshInFlight;
  }

  logout(): Observable<void> {
    const request = new HttpRequest('POST', `${environment.apiBaseUrl}/auth/logout`, null, {
      withCredentials: true,
      headers: this.requestHeaders(),
    });
    return new HttpClient(this.backend).request<EnvelopeLogoutResponse>(request).pipe(
      filter((event) => event instanceof HttpResponse),
      map(() => undefined),
      catchError(() => of(undefined)),
      tap(() => this.session.clear()),
    );
  }

  clearSession(): void {
    this.session.clear();
  }

  private requestHeaders(): HttpHeaders {
    return new HttpHeaders({ 'X-Request-Id': crypto.randomUUID() });
  }
}
