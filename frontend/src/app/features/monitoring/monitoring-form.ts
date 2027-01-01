import { AbstractControl, FormGroup, ValidationErrors } from '@angular/forms';

import { apiFieldErrors } from '../../core/api-error';
import {
  MAX_NAME_LENGTH,
  MAX_RESOLUTION_METERS,
  MIN_RESOLUTION_METERS,
  trimmedNameValidator,
} from '../analyses/analysis-submit-form';

export { MAX_NAME_LENGTH, MAX_RESOLUTION_METERS, MIN_RESOLUTION_METERS };

/**
 * Rule names mirror the backend rule: trimmed, non-blank, at most 120
 * characters, and no control characters anywhere in the trimmed name.
 */
export function monitoringNameValidator(control: AbstractControl<string>): ValidationErrors | null {
  const base = trimmedNameValidator(control);
  if (base) {
    return base;
  }
  return /[\u0000-\u001f\u007f]/.test(control.value.trim()) ? { controlCharacters: true } : null;
}

// Bounds mirror the backend contract and docs: threshold is the physically
// plausible range from SECURITY.md and resolution matches analyses.
export const MIN_THRESHOLD_CELSIUS = -20;
export const MAX_THRESHOLD_CELSIUS = 60;
export const MIN_WINDOW_DAYS = 1;
export const MAX_WINDOW_DAYS = 31;
export const MIN_COOLDOWN_MINUTES = 0;
export const MAX_COOLDOWN_MINUTES = 10080;

function integerInRange(min: number, max: number, errorKey: string) {
  return (control: AbstractControl<number | null>): ValidationErrors | null => {
    const value = control.value;
    if (value === null || Number.isNaN(value)) {
      return { required: true };
    }
    if (!Number.isInteger(value)) {
      return { integer: true };
    }
    return value < min || value > max ? { [errorKey]: true } : null;
  };
}

export const windowDaysValidator = integerInRange(
  MIN_WINDOW_DAYS,
  MAX_WINDOW_DAYS,
  'windowDaysRange',
);
export const cooldownValidator = integerInRange(
  MIN_COOLDOWN_MINUTES,
  MAX_COOLDOWN_MINUTES,
  'cooldownRange',
);
export const resolutionValidator = integerInRange(
  MIN_RESOLUTION_METERS,
  MAX_RESOLUTION_METERS,
  'resolutionRange',
);

export function thresholdValidator(
  control: AbstractControl<number | null>,
): ValidationErrors | null {
  const value = control.value;
  if (value === null || Number.isNaN(value)) {
    return { required: true };
  }
  if (!Number.isFinite(value)) {
    return { thresholdRange: true };
  }
  return value < MIN_THRESHOLD_CELSIUS || value > MAX_THRESHOLD_CELSIUS
    ? { thresholdRange: true }
    : null;
}

export function monitoringControlErrorMessage(control: AbstractControl | null): string | null {
  if (!control || !control.touched || !control.errors) {
    return null;
  }
  const errors = control.errors;
  if (typeof errors['server'] === 'string') return errors['server'];
  if (errors['required']) return 'This field is required.';
  if (errors['controlCharacters']) return 'Remove control characters from the name.';
  if (errors['maxlength']) return `Use at most ${MAX_NAME_LENGTH} characters.`;
  if (errors['integer']) return 'Use a whole number.';
  if (errors['thresholdRange']) {
    return `Use between ${MIN_THRESHOLD_CELSIUS} and ${MAX_THRESHOLD_CELSIUS} °C.`;
  }
  if (errors['windowDaysRange']) {
    return `Use between ${MIN_WINDOW_DAYS} and ${MAX_WINDOW_DAYS} days.`;
  }
  if (errors['cooldownRange']) {
    return `Use between ${MIN_COOLDOWN_MINUTES} and ${MAX_COOLDOWN_MINUTES} minutes (up to 7 days).`;
  }
  if (errors['resolutionRange']) {
    return `Use between ${MIN_RESOLUTION_METERS} and ${MAX_RESOLUTION_METERS} metres.`;
  }
  return 'Check this field.';
}

const SERVER_FIELD_CONTROLS: Readonly<Record<string, string>> = {
  name: 'name',
  areaId: 'areaId',
  metric: 'metric',
  operator: 'operator',
  thresholdCelsius: 'thresholdCelsius',
  windowDays: 'windowDays',
  dataMode: 'dataMode',
  resolutionMeters: 'resolutionMeters',
  cooldownMinutes: 'cooldownMinutes',
  isActive: 'isActive',
};

/**
 * Applies server field errors to matching controls and returns the issues
 * that belong to no control for the form-level alert.
 */
export function applyMonitoringServerErrors(form: FormGroup, error: unknown): string[] {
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
