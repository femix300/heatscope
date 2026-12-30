import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';

import { App } from './app.component';
import { AuthService } from './core/auth.service';

function setup() {
  const auth = {
    user: signal({ displayName: 'Ada', email: 'ada@example.com' }),
    isAuthenticated: signal(true),
    logout: vi.fn(() => of(undefined)),
  };
  TestBed.configureTestingModule({
    imports: [App],
    providers: [provideRouter([]), { provide: AuthService, useValue: auth }],
  });
  const router = TestBed.inject(Router);
  const navigate = vi.spyOn(router, 'navigate').mockResolvedValue(true);
  const fixture = TestBed.createComponent(App);
  fixture.detectChanges();
  return { auth, navigate, fixture };
}

function clickLogout(fixture: ReturnType<typeof setup>['fixture']): void {
  const button = fixture.nativeElement.querySelector('.logout') as HTMLButtonElement | null;
  button?.click();
  fixture.detectChanges();
}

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
