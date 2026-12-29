import type { CellProperties } from '../../api/generated/types.gen';
import { cellPopupLines, cellStyle, heatmapLegend, syntheticNote } from './heatmap';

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

describe('heatmapLegend', () => {
  it('lists all four bands with their thresholds in order', () => {
    expect(heatmapLegend().map((entry) => [entry.label, entry.threshold])).toEqual([
      ['Low', 'below 30 °C'],
      ['Moderate', '30 to below 33 °C'],
      ['High', '33 to below 36 °C'],
      ['Very high', '36 °C and above'],
    ]);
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
    const lines = cellPopupLines(cell(), 'hybrid');
    expect(lines[0]).toContain('High');
    expect(lines.join('\n')).toContain('Mean: 34.3 °C');
    expect(lines.join('\n')).toContain('Cell area: 0.250 km²');
    expect(lines.join('\n')).toContain('Contains synthetic data');
  });

  it('states when a cell has no synthetic data', () => {
    const lines = cellPopupLines(cell({ containsSynthetic: false }), 'real');
    expect(lines.join('\n')).toContain('No synthetic data in this cell.');
  });
});
