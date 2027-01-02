import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';

import { App } from './app.component';
import { AuthService } from './core/auth.service';
import { UnreadAlertsState } from './features/monitoring/monitoring-api.service';

function setup() {
  const auth = {
    user: signal<{ id: string; displayName: string; email: string } | null>({
      id: 'user-1',
      displayName: 'Ada',
      email: 'ada@example.com',
    }),
    isAuthenticated: signal(true),
    logout: vi.fn(() => of(undefined)),
  };
  const unread = { count: signal<number | null>(2), refresh: vi.fn(), clear: vi.fn() };
  TestBed.configureTestingModule({
    imports: [App],
    providers: [
      provideRouter([]),
      { provide: AuthService, useValue: auth },
      { provide: UnreadAlertsState, useValue: unread },
    ],
  });
  const router = TestBed.inject(Router);
  const navigate = vi.spyOn(router, 'navigate').mockResolvedValue(true);
  const fixture = TestBed.createComponent(App);
  fixture.detectChanges();
  return { auth, unread, navigate, fixture };
}

function clickLogout(fixture: ReturnType<typeof setup>['fixture']): void {
  const button = fixture.nativeElement.querySelector('.logout') as HTMLButtonElement | null;
  button?.click();
  fixture.detectChanges();
}

describe('App shell', () => {
  it('shows the monitoring nav entry with the unread badge', () => {
    const { fixture } = setup();
    const text = fixture.nativeElement.textContent ?? '';
    expect(text).toContain('Monitoring');
    expect(fixture.nativeElement.querySelector('.unread-badge')?.textContent?.trim()).toBe('2');
    const link = fixture.nativeElement.querySelector('.nav-monitoring') as HTMLAnchorElement;
    expect(link.getAttribute('aria-label')).toBe('Monitoring, 2 unread alerts');
  });

  it('shows the API keys nav entry', () => {
    const { fixture } = setup();
    const link = [...fixture.nativeElement.querySelectorAll('.main-nav a')].find(
      (candidate: HTMLAnchorElement) => candidate.textContent?.trim() === 'API keys',
    ) as HTMLAnchorElement | undefined;
    expect(link?.getAttribute('href')).toBe('/settings/api-keys');
  });

  it('links to the terms and privacy pages from the footer', () => {
    const { fixture } = setup();
    const hrefs = [...fixture.nativeElement.querySelectorAll('.footer-links a')].map(
      (link: HTMLAnchorElement) => link.getAttribute('href'),
    );
    expect(hrefs).toEqual(['/terms', '/privacy']);
  });

  it('clears and refetches the badge when the signed-in user changes', () => {
    const { auth, unread, fixture } = setup();
    expect(unread.clear).toHaveBeenCalledTimes(1);
    expect(unread.refresh).toHaveBeenCalledTimes(1);

    // Same user object refreshed (new token): no badge churn.
    auth.user.set({ id: 'user-1', displayName: 'Ada', email: 'ada@example.com' });
    fixture.detectChanges();
    expect(unread.refresh).toHaveBeenCalledTimes(1);

    auth.user.set({ id: 'user-2', displayName: 'Bola', email: 'bola@example.com' });
    fixture.detectChanges();
    expect(unread.clear).toHaveBeenCalledTimes(2);
    expect(unread.refresh).toHaveBeenCalledTimes(2);

    auth.user.set(null);
    fixture.detectChanges();
    expect(unread.clear).toHaveBeenCalledTimes(3);
    expect(unread.refresh).toHaveBeenCalledTimes(2);
  });
});

describe('App logout', () => {
  it('navigates to login after a successful logout', () => {
    const { navigate, fixture } = setup();

    clickLogout(fixture);

    expect(navigate).toHaveBeenCalledWith(['/login']);
  });

  it('stays put and reports the failure when logout fails', () => {
    const { auth, navigate, fixture } = setup();
    auth.logout.mockReturnValue(throwError(() => new Error('network down')));

    clickLogout(fixture);

    expect(navigate).not.toHaveBeenCalled();
    expect(fixture.nativeElement.textContent).toContain('still signed in');
  });
});
