import { AbstractControl, FormGroup, ValidationErrors } from '@angular/forms';
import { Subscription } from 'rxjs';

import { apiErrorCode, apiErrorMessage, apiFieldErrors, httpStatus } from '../../core/api-error';

export function trimmedRequired(control: AbstractControl<string>): ValidationErrors | null {
  return control.value.trim() ? null : { required: true };
}

// conflictField covers errors like duplicate-email 409s, which carry no
// field details but belong on one known control.
export function applyServerFieldErrors(
  form: FormGroup,
  error: unknown,
  fieldMap: Readonly<Record<string, string>>,
  conflictField?: string,
): string[] {
  const unmapped: string[] = [];
  const fieldErrors = apiFieldErrors(error);
  for (const [field, issue] of fieldErrors) {
    const controlName = fieldMap[field];
    const control = controlName ? form.get(controlName) : null;
    if (control) {
      control.setErrors({ ...(control.errors ?? {}), server: issue });
      control.markAsTouched();
    } else {
      unmapped.push(issue);
    }
  }
  if (
    fieldErrors.size === 0 &&
    conflictField &&
    (httpStatus(error) === 409 || apiErrorCode(error) === 'CONFLICT')
  ) {
    const control = form.get(conflictField);
    if (control) {
      control.setErrors({
        ...(control.errors ?? {}),
        server: apiErrorMessage(error, 'This value is already in use.'),
      });
      control.markAsTouched();
    }
  }
  return unmapped;
}

export function hasServerErrors(form: FormGroup): boolean {
  return Object.values(form.controls).some(
    (control) => typeof control.errors?.['server'] === 'string',
  );
}

// A server error describes the last submission, not the current value, so
// it must not keep the form invalid once the user edits or resubmits.
export function clearServerErrors(form: FormGroup): void {
  for (const control of Object.values(form.controls)) {
    removeServerError(control);
  }
}

export function clearServerErrorsOnEdit(form: FormGroup): Subscription {
  const subscription = new Subscription();
  for (const control of Object.values(form.controls)) {
    subscription.add(control.valueChanges.subscribe(() => removeServerError(control)));
  }
  return subscription;
}

function removeServerError(control: AbstractControl): void {
  const errors = control.errors;
  if (!errors || !('server' in errors)) {
    return;
  }
  const rest = { ...errors };
  delete rest['server'];
  control.setErrors(Object.keys(rest).length > 0 ? rest : null);
}

export function controlError(control: AbstractControl | null): string | null {
  if (!control || !control.touched || !control.errors) {
    return null;
  }
  const errors = control.errors;
  if (typeof errors['server'] === 'string') return errors['server'];
  if (errors['required']) return 'This field is required.';
  if (errors['email']) return 'Enter a valid email address.';
  if (errors['minlength']) {
    const requiredLength = (errors['minlength'] as { requiredLength: number }).requiredLength;
    return `Use at least ${requiredLength} characters.`;
  }
  if (errors['maxlength']) {
    const requiredLength = (errors['maxlength'] as { requiredLength: number }).requiredLength;
    return `Use at most ${requiredLength} characters.`;
  }
  return 'Check this field.';
}
