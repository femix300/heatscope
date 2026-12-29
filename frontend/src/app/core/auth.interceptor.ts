import {
  HttpErrorResponse,
  HttpEvent,
  HttpHandlerFn,
  HttpInterceptorFn,
  HttpContextToken,
  HttpRequest,
} from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, catchError, switchMap, throwError } from 'rxjs';

import { environment } from '../../environments/environment';
import { AuthService } from './auth.service';
import { SessionStore } from './session-store';

const RETRIED = new HttpContextToken<boolean>(() => false);
const AUTH_PATHS = ['/auth/login', '/auth/register', '/auth/refresh', '/auth/logout'];

export const authInterceptor: HttpInterceptorFn = (
  request: HttpRequest<unknown>,
  next: HttpHandlerFn,
): Observable<HttpEvent<unknown>> => {
  if (!request.url.startsWith(environment.apiBaseUrl)) {
    return next(request);
  }

  const session = inject(SessionStore);
  const auth = inject(AuthService);
  const router = inject(Router);
  const isAuthRequest = AUTH_PATHS.some((path) => request.url.endsWith(path));
  const prepared = prepare(request, isAuthRequest ? null : session.accessToken());

  return next(prepared).pipe(
    catchError((error: unknown) => {
      if (
        isAuthRequest ||
        !(error instanceof HttpErrorResponse) ||
        error.status !== 401 ||
        request.context.get(RETRIED)
      ) {
        return throwError(() => error);
      }
      return auth.refreshSession().pipe(
        switchMap((token) => {
          if (!token) {
            void router.navigate(['/login'], {
              queryParams: { returnUrl: router.url },
            });
            return throwError(() => error);
          }
          const context = request.context.set(RETRIED, true);
          const retry = prepare(request.clone({ context }), token);
          return next(retry);
        }),
      );
    }),
  );
};

function prepare(request: HttpRequest<unknown>, token: string | null): HttpRequest<unknown> {
  const headers: Record<string, string> = {
    'X-Request-Id': request.headers.get('X-Request-Id') ?? crypto.randomUUID(),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return request.clone({ withCredentials: true, setHeaders: headers });
}
