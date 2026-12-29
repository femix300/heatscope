import type { CellProperties, DataMode, HeatBand } from '../../api/generated/types.gen';
import { dataModeLabel, formatNumber, heatBandLabel } from '../../shared/format';

export const HEAT_BANDS: readonly HeatBand[] = ['low', 'moderate', 'high', 'very_high'];

const BAND_COLORS: Record<HeatBand, string> = {
  low: '#2ca25f',
  moderate: '#fec44f',
  high: '#fe9929',
  very_high: '#d7301f',
};

const BAND_THRESHOLDS: Record<HeatBand, string> = {
  low: 'below 30 °C',
  moderate: '30 to below 33 °C',
  high: '33 to below 36 °C',
  very_high: '36 °C and above',
};

export function bandColor(band: HeatBand): string {
  return BAND_COLORS[band];
}

export function bandThresholdLabel(band: HeatBand): string {
  return BAND_THRESHOLDS[band];
}

export interface LegendEntry {
  band: HeatBand;
  label: string;
  threshold: string;
  color: string;
}

export function heatmapLegend(): LegendEntry[] {
  return HEAT_BANDS.map((band) => ({
    band,
    label: heatBandLabel(band),
    threshold: BAND_THRESHOLDS[band],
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
    weight: 1,
    fillColor: color,
    fillOpacity: 0.65,
  };
  if (properties.containsSynthetic) {
    // Dashed outlines keep synthetic cells distinguishable without relying on colour alone.
    style.dashArray = '4 3';
  }
  return style;
}

export function cellPopupLines(properties: CellProperties, mode: DataMode): string[] {
  return [
    `${heatBandLabel(properties.heatBand)} (${BAND_THRESHOLDS[properties.heatBand]})`,
    `Mean: ${formatNumber(properties.meanCelsius)} °C`,
    `Minimum: ${formatNumber(properties.minCelsius)} °C`,
    `Maximum: ${formatNumber(properties.maxCelsius)} °C`,
    `Cell area: ${formatNumber(properties.areaKm2, 3)} km²`,
    properties.containsSynthetic
      ? `Contains synthetic data (${dataModeLabel(mode).toLowerCase()}).`
      : 'No synthetic data in this cell.',
  ];
}
