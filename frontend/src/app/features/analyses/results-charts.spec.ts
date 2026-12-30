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
  heatThresholds: { moderateCelsius: 30, highCelsius: 33, veryHighCelsius: 36 },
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

  it('labels bands with the recorded thresholds, including tuned ones', () => {
    const tuned: AnalysisStatistics = {
      ...statistics,
      heatThresholds: { moderateCelsius: 28.5, highCelsius: 31.25, veryHighCelsius: 34 },
    };
    expect(bandCountData(tuned).map((datum) => datum.threshold)).toEqual([
      'below 28.5 °C',
      '28.5 °C to below 31.25 °C',
      '31.25 °C to below 34 °C',
      '34 °C and above',
    ]);
    expect(JSON.stringify(bandCountsOption(tuned, 'real'))).toContain('34 °C and above');
  });

  it('says thresholds were not recorded for older analyses instead of inventing them', () => {
    const older: AnalysisStatistics = { ...statistics, heatThresholds: null };
    expect(
      bandCountData(older).every((datum) => datum.threshold === 'thresholds not recorded'),
    ).toBe(true);
  });

  it('starts the temperature axis at zero instead of truncating it', () => {
    const option = temperatureOption(statistics, 'real');
    expect(option['yAxis']).toMatchObject({ scale: false, min: 0 });
  });

  it('extends the temperature axis below zero only when the data does', () => {
    const cold: AnalysisStatistics = {
      ...statistics,
      minCelsius: -4.2,
      meanCelsius: -1.5,
      maxCelsius: 2.3,
    };
    expect(temperatureOption(cold, 'real')['yAxis']).toMatchObject({
      scale: false,
      min: -5,
      max: 3,
    });
    const belowZero: AnalysisStatistics = {
      ...statistics,
      minCelsius: -9.5,
      meanCelsius: -6,
      maxCelsius: -2.1,
    };
    expect(temperatureOption(belowZero, 'real')['yAxis']).toMatchObject({ min: -10, max: 0 });
  });

  it('does not claim synthetic content for real data', () => {
    expect(JSON.stringify(bandCountsOption(statistics, 'real'))).not.toContain(
      'labelled synthetic values',
    );
  });
});
