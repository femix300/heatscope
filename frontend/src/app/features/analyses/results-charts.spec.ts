import type { AnalysisStatistics } from '../../api/generated/types.gen';
import {
  bandCountData,
  bandCountsOption,
  temperatureData,
  temperatureOption,
} from './results-charts';

const statistics: AnalysisStatistics = {
  meanCelsius: 32.4,
  minCelsius: 28.1,
  maxCelsius: 37.9,
  cellCount: 42,
  bandCounts: { low: 5, moderate: 12, high: 17, veryHigh: 8 },
};

describe('bandCountData', () => {
  it('shapes band counts in band order with colours and thresholds', () => {
    const data = bandCountData(statistics);
    expect(data.map((datum) => datum.count)).toEqual([5, 12, 17, 8]);
    expect(data.map((datum) => datum.label)).toEqual(['Low', 'Moderate', 'High', 'Very high']);
    expect(data[3]?.threshold).toBe('36 °C and above');
    expect(new Set(data.map((datum) => datum.color)).size).toBe(4);
  });
});

describe('temperatureData', () => {
  it('orders minimum, area-weighted mean, maximum', () => {
    expect(temperatureData(statistics)).toEqual([
      { label: 'Minimum', celsius: 28.1 },
      { label: 'Mean (area-weighted)', celsius: 32.4 },
      { label: 'Maximum', celsius: 37.9 },
    ]);
  });
});

describe('chart options', () => {
  it('labels synthetic content in titles and aria descriptions', () => {
    const bandOption = bandCountsOption(statistics, 'hybrid');
    expect(JSON.stringify(bandOption)).toContain('labelled synthetic values');
    expect(JSON.stringify(bandOption)).toContain('not area share');

    const temperature = temperatureOption(statistics, 'synthetic');
    expect(JSON.stringify(temperature)).toContain('Synthetic data');
  });

  it('does not claim synthetic content for real data', () => {
    expect(JSON.stringify(bandCountsOption(statistics, 'real'))).not.toContain(
      'labelled synthetic values',
    );
  });
});
