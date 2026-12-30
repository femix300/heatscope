import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { FormGroup } from '@angular/forms';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { of, throwError } from 'rxjs';

import { AuthService } from '../../core/auth.service';
import { RegisterComponent } from './register.component';

interface RegisterInternals {
  form: FormGroup;
  submit(): void;
  formError(): string | null;
}

function setup() {
  const auth = { register: vi.fn(() => of({ id: 'user-1' })) };
  const router = { navigate: vi.fn(() => Promise.resolve(true)) };
  TestBed.configureTestingModule({
    imports: [RegisterComponent],
    providers: [
      { provide: AuthService, useValue: auth },
      { provide: Router, useValue: router },
      {
        provide: ActivatedRoute,
        useValue: { snapshot: { queryParamMap: convertToParamMap({}) } },
      },
    ],
  });
  const fixture = TestBed.createComponent(RegisterComponent);
  fixture.detectChanges();
  return {
    auth,
    router,
    fixture,
    component: fixture.componentInstance as unknown as RegisterInternals,
  };
}

describe('RegisterComponent', () => {
  it('keeps the 12-character password minimum', () => {
    const { auth, component } = setup();
    component.form.setValue({
      displayName: '',
      email: 'ada@example.com',
      password: 'short',
    });

    component.submit();

    expect(auth.register).not.toHaveBeenCalled();
  });

  it('shows a duplicate-email conflict on the email field, not as a banner', () => {
    const { auth, fixture, component } = setup();
    const error = new HttpErrorResponse({
      status: 409,
      error: {
        success: false,
        error: { code: 'CONFLICT', message: 'An account with this email already exists.' },
        meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
      },
    });
    auth.register.mockReturnValueOnce(throwError(() => error));
    component.form.setValue({
      displayName: '',
      email: 'ada@example.com',
      password: 'correct horse battery',
    });

    component.submit();
    fixture.detectChanges();

    expect(component.formError()).toBeNull();
    expect(fixture.nativeElement.querySelector('#register-email-error')?.textContent).toContain(
      'already exists',
    );

    component.form.controls['email']?.setValue('ada2@example.com');
    expect(component.form.valid).toBe(true);
    component.submit();
    expect(auth.register).toHaveBeenCalledTimes(2);
  });
});
