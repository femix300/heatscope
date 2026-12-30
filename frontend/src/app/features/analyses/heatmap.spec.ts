import type { CellProperties } from '../../api/generated/types.gen';
import {
  bandThresholdLabel,
  cellPopupLines,
  cellStyle,
  heatmapLegend,
  syntheticNote,
} from './heatmap';

function cell(overrides: Partial<CellProperties> = {}): CellProperties {
  return {
    cellIndex: 0,
    row: 1,
    column: 2,
    centerLatitude: 6.5,
    centerLongitude: 3.4,
    meanCelsius: 34.25,
    minCelsius: 31.5,
    maxCelsius: 36.75,
    heatBand: 'high',
    containsSynthetic: true,
    areaKm2: 0.25,
    ...overrides,
  };
}

const thresholds = { moderateCelsius: 30, highCelsius: 33, veryHighCelsius: 36 };

describe('heatmapLegend', () => {
  it('lists all four bands with their recorded thresholds in order', () => {
    expect(heatmapLegend(thresholds).map((entry) => [entry.label, entry.threshold])).toEqual([
      ['Low', 'below 30 °C'],
      ['Moderate', '30 °C to below 33 °C'],
      ['High', '33 °C to below 36 °C'],
      ['Very high', '36 °C and above'],
    ]);
  });

  it('uses tuned recorded thresholds rather than assumed defaults', () => {
    const tuned = { moderateCelsius: 28.5, highCelsius: 31.25, veryHighCelsius: 34 };
    expect(bandThresholdLabel('moderate', tuned)).toBe('28.5 °C to below 31.25 °C');
    expect(heatmapLegend(tuned)[3]?.threshold).toBe('34 °C and above');
  });

  it('shows bands by name only when thresholds were not recorded', () => {
    expect(heatmapLegend(null).map((entry) => entry.threshold)).toEqual(['', '', '', '']);
    expect(bandThresholdLabel('high', null)).toBe('thresholds not recorded');
    expect(bandThresholdLabel('high', undefined)).toBe('thresholds not recorded');
  });
});

describe('syntheticNote', () => {
  it('labels synthetic and hybrid data and clears real data', () => {
    expect(syntheticNote('synthetic', true)).toContain('Synthetic data');
    expect(syntheticNote('hybrid', true)).toContain('Hybrid data');
    expect(syntheticNote('hybrid', true)).toContain('dashed');
    expect(syntheticNote('real', false)).toContain('no synthetic values');
  });
});

describe('cellStyle', () => {
  it('colours by band and dashes synthetic cells', () => {
    const synthetic = cellStyle(cell());
    expect(synthetic.fillColor).toBe('#fe9929');
    expect(synthetic.dashArray).toBe('4 3');

    const real = cellStyle(cell({ heatBand: 'low', containsSynthetic: false }));
    expect(real.fillColor).toBe('#2ca25f');
    expect(real.dashArray).toBeUndefined();
  });
});

describe('cellPopupLines', () => {
  it('shows band, temperatures, area, and the synthetic flag', () => {
    const lines = cellPopupLines(cell(), 'hybrid', thresholds);
    expect(lines[0]).toBe('High (33 °C to below 36 °C)');
    expect(lines.join('\n')).toContain('Mean: 34.3 °C');
    expect(lines.join('\n')).toContain('Cell area: 0.250 km²');
    expect(lines.join('\n')).toContain('Contains synthetic data');
  });

  it('omits numeric thresholds from the popup when none were recorded', () => {
    const lines = cellPopupLines(cell(), 'hybrid', null);
    expect(lines[0]).toBe('High');
  });

  it('states when a cell has no synthetic data', () => {
    const lines = cellPopupLines(cell({ containsSynthetic: false }), 'real', thresholds);
    expect(lines.join('\n')).toContain('No synthetic data in this cell.');
  });
});
