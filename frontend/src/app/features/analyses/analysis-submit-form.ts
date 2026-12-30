import { AbstractControl, FormGroup, ValidationErrors, ValidatorFn } from '@angular/forms';

import { apiFieldErrors } from '../../core/api-error';

export const MAX_RANGE_DAYS = 92;
export const MIN_RESOLUTION_METERS = 100;
export const MAX_RESOLUTION_METERS = 1000;
export const MAX_NAME_LENGTH = 120;
export const EARLIEST_START_DATE = '1940-01-01';

const DAY_MS = 24 * 60 * 60 * 1000;

export function formatUtcDate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

/** End defaults inside the archive lag; the range is the seven days ending there. */
export function defaultDateRange(now: Date = new Date()): { startDate: string; endDate: string } {
  const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const end = todayUtc - 7 * DAY_MS;
  return {
    startDate: formatUtcDate(new Date(end - 6 * DAY_MS)),
    endDate: formatUtcDate(new Date(end)),
  };
}

export function parseUtcDate(value: string): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) {
    return null;
  }
  const [, year, month, day] = match;
  const time = Date.UTC(Number(year), Number(month) - 1, Number(day));
  // Date.UTC rolls invalid dates over (for example 2026-02-31); reject those.
  return formatUtcDate(new Date(time)) === value ? time : null;
}

export function trimmedNameValidator(control: AbstractControl<string>): ValidationErrors | null {
  const trimmed = control.value.trim();
  if (!trimmed) {
    return { required: true };
  }
  return trimmed.length > MAX_NAME_LENGTH
    ? { maxlength: { requiredLength: MAX_NAME_LENGTH } }
    : null;
}

export function integerResolutionValidator(
  control: AbstractControl<number | null>,
): ValidationErrors | null {
  const value = control.value;
  if (value === null || Number.isNaN(value)) {
    return { required: true };
  }
  if (!Number.isInteger(value)) {
    return { integer: true };
  }
  if (value < MIN_RESOLUTION_METERS || value > MAX_RESOLUTION_METERS) {
    return { resolutionRange: true };
  }
  return null;
}

export function dateRangeValidator(today: () => Date = () => new Date()): ValidatorFn {
  return (group: AbstractControl): ValidationErrors | null => {
    const startValue = group.get('startDate')?.value as string;
    const endValue = group.get('endDate')?.value as string;
    const start = parseUtcDate(startValue ?? '');
    const end = parseUtcDate(endValue ?? '');
    if (start === null || end === null) {
      return { invalidDate: true };
    }
    const errors: ValidationErrors = {};
    if (start < (parseUtcDate(EARLIEST_START_DATE) ?? 0)) {
      errors['startTooEarly'] = true;
    }
    if (end < start) {
      errors['dateOrder'] = true;
    } else if ((end - start) / DAY_MS + 1 > MAX_RANGE_DAYS) {
      errors['rangeTooLong'] = true;
    }
    const now = today();
    const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
    if (start > todayUtc || end > todayUtc) {
      errors['futureDate'] = true;
    }
    return Object.keys(errors).length > 0 ? errors : null;
  };
}

export function controlErrorMessage(control: AbstractControl | null): string | null {
  if (!control || !control.touched || !control.errors) {
    return null;
  }
  const errors = control.errors;
  if (typeof errors['server'] === 'string') return errors['server'];
  if (errors['required']) return 'This field is required.';
  if (errors['maxlength']) return `Use at most ${MAX_NAME_LENGTH} characters.`;
  if (errors['integer']) return 'Use a whole number of metres.';
  if (errors['resolutionRange']) {
    return `Use between ${MIN_RESOLUTION_METERS} and ${MAX_RESOLUTION_METERS} metres.`;
  }
  return 'Check this field.';
}

export function dateRangeErrorMessage(form: FormGroup): string | null {
  if (!form.touched || !form.errors) {
    return null;
  }
  const errors = form.errors;
  // Empty or malformed dates are already reported on the date fields themselves.
  if (errors['invalidDate']) return null;
  if (errors['startTooEarly']) return `Start date must not be before ${EARLIEST_START_DATE}.`;
  if (errors['dateOrder']) return 'End date must be on or after the start date.';
  if (errors['rangeTooLong']) return `The range must be at most ${MAX_RANGE_DAYS} days, inclusive.`;
  if (errors['futureDate']) return 'Dates must not be in the future (UTC).';
  return null;
}

const SERVER_FIELD_CONTROLS: Readonly<Record<string, string>> = {
  name: 'name',
  areaId: 'areaId',
  startDate: 'startDate',
  endDate: 'endDate',
  resolutionMeters: 'resolutionMeters',
  dataMode: 'dataMode',
};

/**
 * Applies server field errors to matching controls and returns the issues
 * that belong to no control (geometry, body, or anything unknown) for the
 * form-level alert.
 */
export function applyAnalysisServerErrors(form: FormGroup, error: unknown): string[] {
  const unmapped: string[] = [];
  for (const [field, issue] of apiFieldErrors(error)) {
    const controlName = SERVER_FIELD_CONTROLS[field];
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
