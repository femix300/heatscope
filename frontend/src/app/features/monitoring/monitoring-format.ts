import { formatDateTime, formatNumber } from '../../shared/format';
import type {
  AlertSuppressedReason,
  MonitoringAlert,
  MonitoringDataMode,
  MonitoringEvaluation,
  MonitoringMetric,
  MonitoringOperator,
  MonitoringRule,
} from './monitoring.models';

export function metricLabel(metric: MonitoringMetric): string {
  switch (metric) {
    case 'mean_temperature':
      return 'Mean temperature';
    case 'max_temperature':
      return 'Maximum temperature';
    case 'min_temperature':
      return 'Minimum temperature';
  }
}

export function operatorLabel(operator: MonitoringOperator): string {
  switch (operator) {
    case 'gt':
      return 'is above';
    case 'gte':
      return 'is at or above';
    case 'lt':
      return 'is below';
    case 'lte':
      return 'is at or below';
  }
}

export function operatorSymbol(operator: MonitoringOperator): string {
  switch (operator) {
    case 'gt':
      return '>';
    case 'gte':
      return '>=';
    case 'lt':
      return '<';
    case 'lte':
      return '<=';
  }
}

export function formatCelsius(value: number): string {
  return `${formatNumber(value, 1)} °C`;
}

interface ConditionParts {
  metric: MonitoringMetric;
  operator: MonitoringOperator;
  thresholdCelsius: number;
  windowDays?: number;
  areaName?: string;
}

/** Plain-English condition, for example for rule rows and alert rows. */
export function conditionSummary(parts: ConditionParts): string {
  const base = `${metricLabel(parts.metric)} ${operatorLabel(parts.operator)} ${formatCelsius(parts.thresholdCelsius)}`;
  const window =
    parts.windowDays === undefined
      ? ''
      : ` over the latest ${parts.windowDays} ${parts.windowDays === 1 ? 'day' : 'days'}`;
  const area = parts.areaName ? ` in ${parts.areaName}` : '';
  return `${base}${window}${area}`;
}

export function ruleConditionSummary(rule: MonitoringRule): string {
  return conditionSummary(rule);
}

export function alertConditionSummary(alert: MonitoringAlert): string {
  return conditionSummary(alert);
}

export function dataModeNote(mode: MonitoringDataMode): string {
  switch (mode) {
    case 'real':
      return 'Real archive data only.';
    case 'synthetic':
      return 'Synthetic data: generated values, labelled synthetic, never observed.';
    case 'hybrid':
      return 'Hybrid: real archive baseline plus labelled synthetic spatial variation.';
  }
}

export function containsSynthetic(mode: MonitoringDataMode): boolean {
  return mode !== 'real';
}

export function suppressedReasonLabel(reason: AlertSuppressedReason): string {
  switch (reason) {
    case 'none':
      return 'No suppression.';
    case 'duplicate_window':
      return 'No new alert: this window was already alerted for this rule.';
    case 'cooldown':
      return 'No new alert: the rule is still in its cooldown period.';
    case 'condition_not_met':
      return 'No alert: the condition was not met.';
  }
}

export function evaluationSummary(evaluation: MonitoringEvaluation): string {
  const observed = `Observed ${formatCelsius(evaluation.observedValueCelsius)} for ${evaluation.windowStart} to ${evaluation.windowEnd}.`;
  if (evaluation.alertCreated) {
    return `${observed} Condition met, and a new alert was created.`;
  }
  if (evaluation.conditionMet) {
    return `${observed} Condition met. ${suppressedReasonLabel(evaluation.suppressedReason)}`;
  }
  return `${observed} Condition not met, so no alert was created.`;
}

export interface ProvenanceLine {
  label: string;
  value: string;
}

function provenanceString(provenance: Record<string, unknown>, key: string): string | null {
  const value = provenance[key];
  return typeof value === 'string' && value.trim() ? value : null;
}

/**
 * Display lines for stored provenance. Only fields actually present are
 * shown, so older or partial records never render invented values.
 */
export function provenanceLines(provenance: Record<string, unknown> | null): ProvenanceLine[] {
  if (!provenance) {
    return [];
  }
  const lines: ProvenanceLine[] = [];
  const provider = provenanceString(provenance, 'provider');
  if (provider) lines.push({ label: 'Provider', value: provider });
  const dataset = provenanceString(provenance, 'dataset');
  if (dataset) lines.push({ label: 'Dataset', value: dataset });
  const retrievedAt = provenanceString(provenance, 'retrievedAt');
  if (retrievedAt) {
    const parsed = new Date(retrievedAt);
    lines.push({
      label: 'Retrieved',
      value: Number.isNaN(parsed.getTime()) ? retrievedAt : `${formatDateTime(retrievedAt)} UTC`,
    });
  }
  if (typeof provenance['containsSynthetic'] === 'boolean') {
    lines.push({
      label: 'Contains synthetic data',
      value: provenance['containsSynthetic'] ? 'Yes' : 'No',
    });
  }
  const attribution = provenanceString(provenance, 'attribution');
  if (attribution) lines.push({ label: 'Attribution', value: attribution });
  return lines;
}

export function provenanceContainsSynthetic(provenance: Record<string, unknown> | null): boolean {
  return provenance?.['containsSynthetic'] === true;
}

/**
 * Whether the provenance block itself renders the synthetic field. Partial
 * provenance can show provider/dataset without it, so suppressing the
 * standalone synthetic label must key off this field, not off any lines.
 */
export function provenanceShowsSyntheticField(provenance: Record<string, unknown> | null): boolean {
  return provenanceLines(provenance).some((line) => line.label === 'Contains synthetic data');
}

export function cooldownLabel(minutes: number): string {
  if (minutes === 0) {
    return 'No cooldown';
  }
  if (minutes % 1440 === 0) {
    const days = minutes / 1440;
    return `${days} ${days === 1 ? 'day' : 'days'} cooldown`;
  }
  if (minutes % 60 === 0) {
    const hours = minutes / 60;
    return `${hours} ${hours === 1 ? 'hour' : 'hours'} cooldown`;
  }
  return `${minutes} ${minutes === 1 ? 'minute' : 'minutes'} cooldown`;
}
