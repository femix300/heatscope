import type {
  CellProperties,
  DataMode,
  HeatBand,
  HeatThresholds,
} from '../../api/generated/types.gen';
import { dataModeLabel, formatNumber, heatBandLabel } from '../../shared/format';

export const HEAT_BANDS: readonly HeatBand[] = ['low', 'moderate', 'high', 'very_high'];

const BAND_COLORS: Record<HeatBand, string> = {
  low: '#2ca25f',
  moderate: '#fec44f',
  high: '#f59e0b',
  very_high: '#ef4444',
};

export function bandColor(band: HeatBand): string {
  return BAND_COLORS[band];
}

function formatThreshold(celsius: number): string {
  return `${celsius} °C`;
}

/**
 * Threshold text from the thresholds recorded with the analysis, never from
 * assumed defaults. Null means the analysis predates recorded thresholds;
 * the label then says so instead of inventing numbers.
 */
export function bandThresholdLabel(
  band: HeatBand,
  thresholds: HeatThresholds | null | undefined,
): string {
  if (!thresholds) {
    return 'thresholds not recorded';
  }
  switch (band) {
    case 'low':
      return `below ${formatThreshold(thresholds.moderateCelsius)}`;
    case 'moderate':
      return `${formatThreshold(thresholds.moderateCelsius)} to below ${formatThreshold(thresholds.highCelsius)}`;
    case 'high':
      return `${formatThreshold(thresholds.highCelsius)} to below ${formatThreshold(thresholds.veryHighCelsius)}`;
    case 'very_high':
      return `${formatThreshold(thresholds.veryHighCelsius)} and above`;
  }
}

export interface LegendEntry {
  band: HeatBand;
  label: string;
  threshold: string;
  color: string;
}

export function heatmapLegend(thresholds: HeatThresholds | null | undefined): LegendEntry[] {
  return HEAT_BANDS.map((band) => ({
    band,
    label: heatBandLabel(band),
    threshold: thresholds ? bandThresholdLabel(band, thresholds) : '',
    color: BAND_COLORS[band],
  }));
}

export function syntheticNote(mode: DataMode, containsSynthetic: boolean): string {
  if (mode === 'synthetic') {
    return 'Synthetic data: every cell on this map is generated, not observed.';
  }
  if (mode === 'hybrid' || containsSynthetic) {
    return 'Hybrid data: a real archive baseline plus labelled synthetic spatial variation. Cells containing synthetic variation have dashed outlines.';
  }
  return 'Real archive data: no synthetic values in these cells.';
}

export interface CellStyle {
  color: string;
  weight: number;
  fillColor: string;
  fillOpacity: number;
  dashArray?: string;
}

export function cellStyle(properties: CellProperties): CellStyle {
  const color = BAND_COLORS[properties.heatBand];
  const style: CellStyle = {
    color,
    weight: 1.5,
    fillColor: color,
    fillOpacity: 0.5,
  };
  if (properties.containsSynthetic) {
    // Dashed outlines keep synthetic cells distinguishable without relying on colour alone.
    style.dashArray = '4 3';
  }
  return style;
}

export function cellPopupLines(
  properties: CellProperties,
  mode: DataMode,
  thresholds: HeatThresholds | null | undefined,
): string[] {
  return [
    thresholds
      ? `${heatBandLabel(properties.heatBand)} (${bandThresholdLabel(properties.heatBand, thresholds)})`
      : heatBandLabel(properties.heatBand),
    `Mean: ${formatNumber(properties.meanCelsius)} °C`,
    `Minimum: ${formatNumber(properties.minCelsius)} °C`,
    `Maximum: ${formatNumber(properties.maxCelsius)} °C`,
    `Cell area: ${formatNumber(properties.areaKm2, 3)} km²`,
    properties.containsSynthetic
      ? `Contains synthetic data (${dataModeLabel(mode).toLowerCase()}).`
      : 'No synthetic data in this cell.',
  ];
}
