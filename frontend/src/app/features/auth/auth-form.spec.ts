import { FormControl, FormGroup, Validators } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';

import {
  applyServerFieldErrors,
  clearServerErrors,
  clearServerErrorsOnEdit,
  controlError,
  hasServerErrors,
  trimmedRequired,
} from './auth-form';

describe('auth form validation', () => {
  it('rejects blank and short values with readable messages', () => {
    const email = new FormControl('   ', {
      nonNullable: true,
      validators: [trimmedRequired, Validators.email],
    });
    email.markAsTouched();
    expect(controlError(email)).toBe('This field is required.');

    const password = new FormControl('short', {
      nonNullable: true,
      validators: [Validators.minLength(12)],
    });
    password.markAsTouched();
    expect(controlError(password)).toBe('Use at least 12 characters.');
  });

  it('maps server field errors onto controls and returns unmapped issues', () => {
    const form = new FormGroup({
      email: new FormControl('', { nonNullable: true }),
      password: new FormControl('', { nonNullable: true }),
    });
    const error = new HttpErrorResponse({
      status: 400,
      error: {
        success: false,
        error: {
          code: 'VALIDATION_ERROR',
          message: 'Validation failed.',
          details: [
            { field: 'email', issue: 'Email is already registered.' },
            { field: 'body', issue: 'Request body must be valid JSON.' },
          ],
        },
        meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
      },
    });

    const unmapped = applyServerFieldErrors(form, error, {
      email: 'email',
      password: 'password',
    });
    expect(controlError(form.controls.email)).toBe('Email is already registered.');
    expect(unmapped).toEqual(['Request body must be valid JSON.']);
  });

  it('maps a duplicate-email conflict without field details onto email', () => {
    const form = new FormGroup({
      email: new FormControl('ada@example.com', { nonNullable: true }),
      password: new FormControl('correct horse battery', { nonNullable: true }),
    });
    const error = new HttpErrorResponse({
      status: 409,
      error: {
        success: false,
        error: { code: 'CONFLICT', message: 'An account with this email already exists.' },
        meta: { requestId: 'request-1', timestamp: '2026-12-29T00:00:00Z' },
      },
    });

    const unmapped = applyServerFieldErrors(
      form,
      error,
      { email: 'email', password: 'password' },
      'email',
    );
    expect(unmapped).toEqual([]);
    expect(controlError(form.controls.email)).toBe('An account with this email already exists.');
    expect(hasServerErrors(form)).toBe(true);
  });

  it('clears a server error when the field is edited, keeping validator errors', () => {
    const form = new FormGroup({
      email: new FormControl('ada@example.com', {
        nonNullable: true,
        validators: [Validators.email],
      }),
      displayName: new FormControl('Ada', { nonNullable: true }),
    });
    const subscription = clearServerErrorsOnEdit(form);
    form.controls.email.setErrors({ server: 'Email is already registered.' });
    form.controls.displayName.setErrors({ server: 'Display name is taken.' });
    form.controls.email.markAsTouched();
    form.controls.displayName.markAsTouched();
    expect(form.invalid).toBe(true);

    form.controls.email.setValue('not-an-email');
    expect(controlError(form.controls.email)).toBe('Enter a valid email address.');

    form.controls.displayName.setValue('Ada Lovelace');
    expect(form.controls.displayName.errors).toBeNull();
    subscription.unsubscribe();
  });

  it('clearing server errors unblocks resubmission', () => {
    const form = new FormGroup({
      email: new FormControl('ada@example.com', {
        nonNullable: true,
        validators: [Validators.email],
      }),
    });
    form.controls.email.setErrors({ server: 'Email is already registered.' });
    expect(form.invalid).toBe(true);

    clearServerErrors(form);
    expect(form.valid).toBe(true);
    expect(hasServerErrors(form)).toBe(false);
  });
});
