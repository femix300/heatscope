import type { AnalysisStage, AnalysisStatus, DataMode, HeatBand } from '../api/generated/types.gen';

export function formatDateTime(value: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'UTC',
  }).format(new Date(value));
}

export function formatNumber(value: number, digits = 1): string {
  return new Intl.NumberFormat('en-GB', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function statusLabel(status: AnalysisStatus): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

export function stageLabel(stage: AnalysisStage): string {
  return stage.charAt(0).toUpperCase() + stage.slice(1);
}

export function dataModeLabel(mode: DataMode): string {
  switch (mode) {
    case 'real':
      return 'Real archive data';
    case 'synthetic':
      return 'Synthetic data';
    case 'hybrid':
      return 'Hybrid: real baseline + synthetic variation';
  }
}

export function heatBandLabel(band: HeatBand): string {
  switch (band) {
    case 'low':
      return 'Low';
    case 'moderate':
      return 'Moderate';
    case 'high':
      return 'High';
    case 'very_high':
      return 'Very high';
  }
}
