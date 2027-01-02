import { ChangeDetectionStrategy, Component, DestroyRef, inject, signal } from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { finalize } from 'rxjs';

import type { RegisterRequest } from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AuthService } from '../../core/auth.service';
import { BrandComponent } from '../../shared/brand.component';
import {
  applyServerFieldErrors,
  clearServerErrors,
  clearServerErrorsOnEdit,
  controlError,
  hasServerErrors,
  trimmedRequired,
} from './auth-form';

@Component({
  selector: 'app-register',
  imports: [ReactiveFormsModule, RouterLink, BrandComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './register.component.html',
  styleUrl: './auth-page.css',
})
export class RegisterComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly form = new FormGroup({
    displayName: new FormControl('', {
      nonNullable: true,
      validators: [Validators.maxLength(120)],
    }),
    email: new FormControl('', {
      nonNullable: true,
      validators: [trimmedRequired, Validators.email],
    }),
    password: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.minLength(12), Validators.maxLength(128)],
    }),
  });
  protected readonly submitting = signal(false);
  protected readonly formError = signal<string | null>(null);

  constructor() {
    const subscription = clearServerErrorsOnEdit(this.form);
    this.destroyRef.onDestroy(() => subscription.unsubscribe());
  }

  protected errorFor(controlName: 'displayName' | 'email' | 'password'): string | null {
    return controlError(this.form.controls[controlName]);
  }

  protected submit(): void {
    this.formError.set(null);
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const payload: RegisterRequest = {
      email: value.email.trim().toLowerCase(),
      password: value.password,
    };
    const displayName = value.displayName.trim();
    if (displayName) {
      payload.displayName = displayName;
    }
    this.submitting.set(true);
    this.auth
      .register(payload)
      .pipe(finalize(() => this.submitting.set(false)))
      .subscribe({
        next: () => {
          void this.router.navigate(['/login'], { queryParams: { registered: '1' } });
        },
        error: (error: unknown) => {
          const unmapped = applyServerFieldErrors(
            this.form,
            error,
            {
              displayName: 'displayName',
              email: 'email',
              password: 'password',
            },
            'email',
          );
          this.formError.set(
            unmapped[0] ??
              (hasServerErrors(this.form)
                ? null
                : apiErrorMessage(
                    error,
                    'Could not create the account. Check the form and try again.',
                  )),
          );
        },
      });
  }
}
