import { HttpErrorResponse } from '@angular/common/http';
import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { FormGroup } from '@angular/forms';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { of, throwError } from 'rxjs';

import { AuthService } from '../../core/auth.service';
import { LoginComponent } from './login.component';

interface LoginInternals {
  form: FormGroup;
  submit(): void;
}

function setup(queryParams: Record<string, string> = {}) {
  const auth = {
    login: vi.fn(() => of({ id: 'user-1' })),
    restore: vi.fn(() => of(false)),
    isAuthenticated: signal(false),
    restoreUnavailable: signal(false),
  };
  const router = { navigateByUrl: vi.fn(() => Promise.resolve(true)) };
  TestBed.configureTestingModule({
    imports: [LoginComponent],
    providers: [
      { provide: AuthService, useValue: auth },
      { provide: Router, useValue: router },
      {
        provide: ActivatedRoute,
        useValue: { snapshot: { queryParamMap: convertToParamMap(queryParams) } },
      },
    ],
  });
  const fixture = TestBed.createComponent(LoginComponent);
  fixture.detectChanges();
  return {
    auth,
    router,
    fixture,
    component: fixture.componentInstance as unknown as LoginInternals,
  };
}

describe('LoginComponent', () => {
  it('keeps the editorial intro without eyebrow or numbered points', () => {
    const { fixture } = setup();
    const text = fixture.nativeElement.textContent ?? '';
    expect(text).toContain('Lagos is heating up.');
    expect(text).toContain('Synthetic spatial variation always labelled');
    expect(text).not.toContain('Urban heat intelligence');
    expect(fixture.nativeElement.querySelector('.point-index')).toBeNull();
    expect(fixture.nativeElement.querySelector('.eyebrow')).toBeNull();
  });

  it('accepts a password shorter than the registration minimum', () => {
    const { auth, component } = setup();
    component.form.setValue({ email: 'ada@example.com', password: 'short' });

    component.submit();

    expect(auth.login).toHaveBeenCalledWith({ email: 'ada@example.com', password: 'short' });
  });

  it('does not let a server field error block resubmission', () => {
    const { auth, component } = setup();
    const error = new HttpErrorResponse({
      status: 400,
      error: {
        success: false,
        error: {
          code: 'VALIDATION_ERROR',
          message: 'Validation failed.',
          details: [{ field: 'email', issue: 'Email is not registered.' }],
        },
        meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
      },
    });
    auth.login.mockReturnValueOnce(throwError(() => error));
    component.form.setValue({ email: 'ada@example.com', password: 'correct horse' });

    component.submit();
    expect(component.form.invalid).toBe(true);

    component.submit();
    expect(auth.login).toHaveBeenCalledTimes(2);
  });

  it('offers a session retry after a transient restore failure', () => {
    const { auth, router, fixture } = setup({ session: 'unavailable', returnUrl: '/areas' });
    auth.restore.mockReturnValue(of(true));

    const button = [...fixture.nativeElement.querySelectorAll('button')].find(
      (element: HTMLButtonElement) => element.textContent?.includes('Try again'),
    ) as HTMLButtonElement | undefined;
    expect(fixture.nativeElement.textContent).toContain('could not check whether you are');
    button?.click();

    expect(auth.restore).toHaveBeenCalledTimes(1);
    expect(router.navigateByUrl).toHaveBeenCalledWith('/areas');
  });
});
