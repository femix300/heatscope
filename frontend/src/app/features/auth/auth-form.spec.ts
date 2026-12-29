import { FormControl, FormGroup, Validators } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';

import { applyServerFieldErrors, controlError, trimmedRequired } from './auth-form';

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
});
