import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  effect,
  inject,
  signal,
} from '@angular/core';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { finalize } from 'rxjs';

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
  selector: 'app-login',
  imports: [ReactiveFormsModule, RouterLink, BrandComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './login.component.html',
  styleUrl: './auth-page.css',
})
export class LoginComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly form = new FormGroup({
    email: new FormControl('', {
      nonNullable: true,
      validators: [trimmedRequired, Validators.email],
    }),
    // No minimum length: the policy belongs to registration, and a login
    // form must accept passwords issued under older rules.
    password: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.maxLength(128)],
    }),
  });
  protected readonly submitting = signal(false);
  protected readonly formError = signal<string | null>(null);
  protected readonly registered = this.route.snapshot.queryParamMap.get('registered') === '1';
  protected readonly sessionUnavailable = signal(
    this.route.snapshot.queryParamMap.get('session') === 'unavailable',
  );
  protected readonly retryingRestore = signal(false);

  constructor() {
    const subscription = clearServerErrorsOnEdit(this.form);
    this.destroyRef.onDestroy(() => subscription.unsubscribe());
    // A restore that lands after its timeout signs the user in while this
    // page is showing; send them where they were headed.
    effect(() => {
      if (this.auth.isAuthenticated() && this.sessionUnavailable()) {
        this.navigateAfterLogin();
      }
    });
  }

  protected errorFor(controlName: 'email' | 'password'): string | null {
    return controlError(this.form.controls[controlName]);
  }

  protected retryRestore(): void {
    if (this.retryingRestore()) {
      return;
    }
    this.retryingRestore.set(true);
    this.auth
      .restore()
      .pipe(finalize(() => this.retryingRestore.set(false)))
      .subscribe((restored) => {
        if (restored) {
          this.navigateAfterLogin();
        } else if (!this.auth.restoreUnavailable()) {
          // Definitive answer now: the session really is gone.
          this.sessionUnavailable.set(false);
        }
      });
  }

  protected submit(): void {
    this.formError.set(null);
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    this.submitting.set(true);
    this.auth
      .login({ email: value.email.trim().toLowerCase(), password: value.password })
      .pipe(finalize(() => this.submitting.set(false)))
      .subscribe({
        next: () => this.navigateAfterLogin(),
        error: (error: unknown) => {
          const unmapped = applyServerFieldErrors(this.form, error, {
            email: 'email',
            password: 'password',
          });
          this.formError.set(
            unmapped[0] ??
              (hasServerErrors(this.form)
                ? null
                : apiErrorMessage(error, 'Could not log in. Check your details and try again.')),
          );
        },
      });
  }

  private navigateAfterLogin(): void {
    const returnUrl = this.route.snapshot.queryParamMap.get('returnUrl');
    void this.router.navigateByUrl(
      returnUrl && returnUrl.startsWith('/') && !returnUrl.startsWith('//')
        ? returnUrl
        : '/dashboard',
    );
  }
}
