import { HttpErrorResponse } from '@angular/common/http';
import { FormControl, FormGroup } from '@angular/forms';

import {
  applyAnalysisServerErrors,
  dateRangeValidator,
  defaultDateRange,
  integerResolutionValidator,
  parseUtcDate,
  trimmedNameValidator,
} from './analysis-submit-form';

describe('defaultDateRange', () => {
  it('ends seven days before today UTC and starts six days before that', () => {
    expect(defaultDateRange(new Date('2026-12-29T23:30:00Z'))).toEqual({
      startDate: '2026-12-16',
      endDate: '2026-12-22',
    });
  });

  it('crosses month boundaries in UTC', () => {
    expect(defaultDateRange(new Date('2027-01-03T00:30:00Z'))).toEqual({
      startDate: '2026-12-21',
      endDate: '2026-12-27',
    });
  });
});

describe('parseUtcDate', () => {
  it('rejects rolled-over calendar dates', () => {
    expect(parseUtcDate('2026-02-31')).toBeNull();
    expect(parseUtcDate('22-12-2026')).toBeNull();
    expect(parseUtcDate('2026-12-22')).not.toBeNull();
  });
});

describe('dateRangeValidator', () => {
  const validate = dateRangeValidator(() => new Date('2026-12-29T12:00:00Z'));

  function group(startDate: string, endDate: string): FormGroup {
    return new FormGroup({
      startDate: new FormControl(startDate, { nonNullable: true }),
      endDate: new FormControl(endDate, { nonNullable: true }),
    });
  }

  it('accepts a 92-day inclusive range', () => {
    expect(validate(group('2026-09-21', '2026-12-21'))).toBeNull();
  });

  it('rejects a 93-day inclusive range', () => {
    expect(validate(group('2026-09-20', '2026-12-21'))).toEqual({ rangeTooLong: true });
  });

  it('rejects reversed and future dates', () => {
    expect(validate(group('2026-12-22', '2026-12-16'))).toEqual({ dateOrder: true });
    expect(validate(group('2026-12-28', '2026-12-30'))).toEqual({ futureDate: true });
  });
});

describe('field validators', () => {
  it('requires a non-blank name within the trimmed limit', () => {
    expect(trimmedNameValidator(new FormControl('   ', { nonNullable: true }))).toEqual({
      required: true,
    });
    expect(
      trimmedNameValidator(new FormControl(` ${'a'.repeat(121)} `, { nonNullable: true })),
    ).toEqual({ maxlength: { requiredLength: 120 } });
    expect(trimmedNameValidator(new FormControl(' Heat check ', { nonNullable: true }))).toBeNull();
  });

  it('requires a whole-number resolution in range', () => {
    expect(integerResolutionValidator(new FormControl<number | null>(null))).toEqual({
      required: true,
    });
    expect(integerResolutionValidator(new FormControl<number | null>(250.5))).toEqual({
      integer: true,
    });
    expect(integerResolutionValidator(new FormControl<number | null>(99))).toEqual({
      resolutionRange: true,
    });
    expect(integerResolutionValidator(new FormControl<number | null>(1000))).toBeNull();
  });
});

describe('applyAnalysisServerErrors', () => {
  it('maps known fields to controls and returns the rest unmapped', () => {
    const form = new FormGroup({
      name: new FormControl('', { nonNullable: true }),
      endDate: new FormControl('', { nonNullable: true }),
    });
    const error = new HttpErrorResponse({
      status: 400,
      error: {
        success: false,
        error: {
          code: 'VALIDATION_ERROR',
          message: 'Validation failed.',
          details: [
            { field: 'endDate', issue: 'End date is inside the archive lag.' },
            { field: 'geometry', issue: 'Area geometry is unusable.' },
            { field: 'body', issue: 'Request body is malformed.' },
          ],
        },
        meta: { requestId: 'req-1', timestamp: '2026-12-29T08:00:00Z' },
      },
    });

    const unmapped = applyAnalysisServerErrors(form, error);
    expect(form.controls.endDate.errors).toEqual({
      server: 'End date is inside the archive lag.',
    });
    expect(unmapped).toEqual(['Area geometry is unusable.', 'Request body is malformed.']);
  });
});
