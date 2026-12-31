// Local mirror of the Phase 6 backend contract. The generated OpenAPI types
// replace these once the backend schema is regenerated; do not edit the
// generated files by hand in the meantime.

export type MonitoringMetric = 'mean_temperature' | 'max_temperature' | 'min_temperature';
export type MonitoringOperator = 'gt' | 'gte' | 'lt' | 'lte';
export type MonitoringDataMode = 'real' | 'synthetic' | 'hybrid';
export type AlertSuppressedReason = 'none' | 'duplicate_window' | 'cooldown' | 'condition_not_met';

export interface MonitoringRule {
  id: string;
  name: string;
  areaId: string;
  areaName: string;
  metric: MonitoringMetric;
  operator: MonitoringOperator;
  thresholdCelsius: number;
  windowDays: number;
  dataMode: MonitoringDataMode;
  resolutionMeters: number;
  cooldownMinutes: number;
  isActive: boolean;
  lastEvaluatedAt: string | null;
  lastObservedValueCelsius: number | null;
  lastWindowStart: string | null;
  lastWindowEnd: string | null;
  lastConditionMet: boolean | null;
  lastAlertAt: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface MonitoringRuleWrite {
  name: string;
  areaId: string;
  metric: MonitoringMetric;
  operator: MonitoringOperator;
  thresholdCelsius: number;
  windowDays: number;
  dataMode: MonitoringDataMode;
  resolutionMeters: number;
  cooldownMinutes: number;
  isActive: boolean;
}

export type MonitoringRuleUpdate = Partial<MonitoringRuleWrite>;

export interface MonitoringEvaluation {
  windowStart: string;
  windowEnd: string;
  observedValueCelsius: number;
  conditionMet: boolean;
  alertCreated: boolean;
  suppressedReason: AlertSuppressedReason;
  alertId: string | null;
  provenance: Record<string, unknown> | null;
}

export interface MonitoringEvaluateResult {
  rule: MonitoringRule;
  evaluation: MonitoringEvaluation;
}

export interface MonitoringAlert {
  id: string;
  ruleId: string;
  ruleName: string;
  areaId: string;
  areaName: string;
  metric: MonitoringMetric;
  operator: MonitoringOperator;
  thresholdCelsius: number;
  observedValueCelsius: number;
  windowStart: string;
  windowEnd: string;
  dataMode: MonitoringDataMode;
  containsSynthetic: boolean;
  provenance: Record<string, unknown> | null;
  message: string;
  isRead: boolean;
  readAt: string | null;
  createdAt: string;
}

export interface RuleListQuery {
  page?: number;
  limit?: number;
  sort?: string;
}

export interface AlertListQuery {
  read?: boolean;
  ruleId?: string;
  page?: number;
  limit?: number;
  sort?: string;
}
