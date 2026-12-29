import { AbstractControl, FormGroup, ValidationErrors } from '@angular/forms';

import { apiFieldErrors } from '../../core/api-error';

export function trimmedRequired(control: AbstractControl<string>): ValidationErrors | null {
  return control.value.trim() ? null : { required: true };
}

export function applyServerFieldErrors(
  form: FormGroup,
  error: unknown,
  fieldMap: Readonly<Record<string, string>>,
): string[] {
  const unmapped: string[] = [];
  for (const [field, issue] of apiFieldErrors(error)) {
    const controlName = fieldMap[field];
    const control = controlName ? form.get(controlName) : null;
    if (control) {
      control.setErrors({ ...(control.errors ?? {}), server: issue });
      control.markAsTouched();
    } else {
      unmapped.push(issue);
    }
  }
  return unmapped;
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
