import { FormControl } from '@angular/forms';

import {
  conditionSummary,
  cooldownLabel,
  evaluationSummary,
  provenanceContainsSynthetic,
  provenanceLines,
  provenanceShowsSyntheticField,
  suppressedReasonLabel,
} from './monitoring-format';
import {
  cooldownValidator,
  monitoringNameValidator,
  thresholdValidator,
  windowDaysValidator,
} from './monitoring-form';
import type { MonitoringEvaluation } from './monitoring.models';

describe('monitoring condition summary', () => {
  it('renders plain English with window and area', () => {
    expect(
      conditionSummary({
        metric: 'mean_temperature',
        operator: 'gte',
        thresholdCelsius: 33,
        windowDays: 7,
        areaName: 'Shomolu',
      }),
    ).toBe('Mean temperature is at or above 33.0 °C over the latest 7 days in Shomolu');
  });

  it('handles singular day and below conditions', () => {
    expect(
      conditionSummary({
        metric: 'min_temperature',
        operator: 'lt',
        thresholdCelsius: 20.5,
        windowDays: 1,
      }),
    ).toBe('Minimum temperature is below 20.5 °C over the latest 1 day');
  });
});

describe('monitoring evaluation summary', () => {
  const base: MonitoringEvaluation = {
    windowStart: '2026-12-17',
    windowEnd: '2026-12-23',
    observedValueCelsius: 34.2,
    conditionMet: true,
    alertCreated: true,
    suppressedReason: 'none',
    alertId: 'alert-1',
    provenance: null,
  };

  it('reports a created alert', () => {
    expect(evaluationSummary(base)).toContain('new alert was created');
    expect(evaluationSummary(base)).toContain('34.2 °C');
  });

  it('reports cooldown and duplicate suppression', () => {
    expect(
      evaluationSummary({ ...base, alertCreated: false, suppressedReason: 'cooldown' }),
    ).toContain('cooldown');
    expect(suppressedReasonLabel('duplicate_window')).toContain('already alerted');
  });

  it('reports an unmet condition', () => {
    expect(
      evaluationSummary({
        ...base,
        conditionMet: false,
        alertCreated: false,
        suppressedReason: 'condition_not_met',
      }),
    ).toContain('Condition not met');
  });
});

describe('monitoring form validators', () => {
  it('enforces the threshold range', () => {
    expect(thresholdValidator(new FormControl(33))).toBeNull();
    expect(thresholdValidator(new FormControl(61))).toEqual({ thresholdRange: true });
    expect(thresholdValidator(new FormControl(-21))).toEqual({ thresholdRange: true });
    expect(thresholdValidator(new FormControl<number | null>(null))).toEqual({ required: true });
  });

  it('enforces whole-number window and cooldown bounds', () => {
    expect(windowDaysValidator(new FormControl(7))).toBeNull();
    expect(windowDaysValidator(new FormControl(0))).toEqual({ windowDaysRange: true });
    expect(windowDaysValidator(new FormControl(32))).toEqual({ windowDaysRange: true });
    expect(windowDaysValidator(new FormControl(1.5))).toEqual({ integer: true });
    expect(cooldownValidator(new FormControl(0))).toBeNull();
    expect(cooldownValidator(new FormControl(-1))).toEqual({ cooldownRange: true });
    expect(cooldownValidator(new FormControl(10081))).toEqual({ cooldownRange: true });
  });

  it('labels cooldowns in plain units', () => {
    expect(cooldownLabel(0)).toBe('No cooldown');
    expect(cooldownLabel(360)).toBe('6 hours cooldown');
    expect(cooldownLabel(1440)).toBe('1 day cooldown');
    expect(cooldownLabel(45)).toBe('45 minutes cooldown');
  });
});

describe('monitoring provenance lines', () => {
  it('renders only present fields with synthetic labelling', () => {
    const lines = provenanceLines({
      provider: 'hybrid',
      dataset: 'ERA5 + synthetic',
      retrievedAt: '2026-12-31T08:00:00Z',
      containsSynthetic: true,
      attribution: 'Weather data by Open-Meteo.com (CC BY 4.0).',
    });
    expect(lines.map((line) => line.label)).toEqual([
      'Provider',
      'Dataset',
      'Retrieved',
      'Contains synthetic data',
      'Attribution',
    ]);
    expect(lines.find((line) => line.label === 'Contains synthetic data')?.value).toBe('Yes');
    expect(provenanceLines(null)).toEqual([]);
    expect(provenanceContainsSynthetic({ containsSynthetic: true })).toBe(true);
    expect(provenanceContainsSynthetic(null)).toBe(false);
    expect(provenanceShowsSyntheticField({ containsSynthetic: true })).toBe(true);
    expect(provenanceShowsSyntheticField({ containsSynthetic: false })).toBe(true);
  });

  it('does not treat partial provenance as showing the synthetic field', () => {
    const partial = { provider: 'hybrid', dataset: 'ERA5 + synthetic' };
    expect(provenanceLines(partial).map((line) => line.label)).toEqual(['Provider', 'Dataset']);
    expect(provenanceShowsSyntheticField(partial)).toBe(false);
    expect(provenanceShowsSyntheticField(null)).toBe(false);
  });

  it('rejects control characters in rule names', () => {
    expect(
      monitoringNameValidator(new FormControl('Heat watch', { nonNullable: true })),
    ).toBeNull();
    expect(
      monitoringNameValidator(new FormControl('Heat\u0007watch', { nonNullable: true })),
    ).toEqual({
      controlCharacters: true,
    });
    expect(monitoringNameValidator(new FormControl('   ', { nonNullable: true }))).toEqual({
      required: true,
    });
  });
});
