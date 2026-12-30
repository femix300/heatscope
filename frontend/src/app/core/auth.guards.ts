import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';

import { SessionStore } from './session-store';

export const authGuard: CanActivateFn = (_route, state) => {
  const session = inject(SessionStore);
  const router = inject(Router);
  if (session.isAuthenticated()) {
    return true;
  }
  // A transient restore failure is not a logout: flag it so the login page
  // can offer a retry instead of implying the session is gone.
  const queryParams: Record<string, string> = { returnUrl: state.url };
  if (session.restoreUnavailable()) {
    queryParams['session'] = 'unavailable';
  }
  return router.createUrlTree(['/login'], { queryParams });
};

export const guestGuard: CanActivateFn = () => {
  const session = inject(SessionStore);
  const router = inject(Router);
  return session.isAuthenticated() ? router.createUrlTree(['/dashboard']) : true;
};
