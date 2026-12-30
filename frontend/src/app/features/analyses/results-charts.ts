import type { EChartsCoreOption } from 'echarts/core';

import type { AnalysisStatistics, DataMode, HeatBand } from '../../api/generated/types.gen';
import { dataModeLabel, heatBandLabel } from '../../shared/format';
import { HEAT_BANDS, bandColor, bandThresholdLabel } from './heatmap';

export interface BandCountDatum {
  band: HeatBand;
  label: string;
  threshold: string;
  count: number;
  color: string;
}

export function bandCountData(statistics: AnalysisStatistics): BandCountDatum[] {
  const counts: Record<HeatBand, number> = {
    low: statistics.bandCounts.low,
    moderate: statistics.bandCounts.moderate,
    high: statistics.bandCounts.high,
    very_high: statistics.bandCounts.veryHigh,
  };
  return HEAT_BANDS.map((band) => ({
    band,
    label: heatBandLabel(band),
    threshold: bandThresholdLabel(band, statistics.heatThresholds),
    count: counts[band],
    color: bandColor(band),
  }));
}

export interface TemperatureDatum {
  label: string;
  celsius: number;
}

export function temperatureData(statistics: AnalysisStatistics): TemperatureDatum[] {
  return [
    { label: 'Minimum', celsius: statistics.minCelsius },
    { label: 'Mean (area-weighted)', celsius: statistics.meanCelsius },
    { label: 'Maximum', celsius: statistics.maxCelsius },
  ];
}

function modeSubtext(mode: DataMode): string {
  return mode === 'real'
    ? dataModeLabel(mode)
    : `${dataModeLabel(mode)} — includes labelled synthetic values`;
}

export function bandCountsOption(
  statistics: AnalysisStatistics,
  mode: DataMode,
): EChartsCoreOption {
  const data = bandCountData(statistics);
  return {
    title: { text: 'Cells per heat band', subtext: modeSubtext(mode), left: 'left' },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 48, right: 16, top: 72, bottom: 64 },
    xAxis: {
      type: 'category',
      data: data.map((datum) => datum.label),
      axisLabel: { interval: 0, rotate: 0 },
    },
    yAxis: { type: 'value', name: 'Cells', minInterval: 1 },
    series: [
      {
        name: 'Cell count',
        type: 'bar',
        data: data.map((datum) => ({
          value: datum.count,
          itemStyle: { color: datum.color },
        })),
        label: { show: true, position: 'top' },
      },
    ],
    aria: {
      enabled: true,
      description: `Bar chart of cell counts per heat band. ${data
        .map((datum) => `${datum.label} (${datum.threshold}): ${datum.count} cells`)
        .join('. ')}. Counts are numbers of cells, not area share. ${modeSubtext(mode)}.`,
    },
  };
}

export function temperatureOption(
  statistics: AnalysisStatistics,
  mode: DataMode,
): EChartsCoreOption {
  const data = temperatureData(statistics);
  const axisMin = Math.min(0, Math.floor(Math.min(...data.map((datum) => datum.celsius))));
  const axisMax = Math.max(
    axisMin + 1,
    Math.ceil(Math.max(0, ...data.map((datum) => datum.celsius))),
  );
  return {
    title: { text: 'Temperature summary (°C)', subtext: modeSubtext(mode), left: 'left' },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 48, right: 16, top: 72, bottom: 72 },
    xAxis: {
      type: 'category',
      data: data.map((datum) => datum.label),
      axisLabel: { interval: 0 },
    },
    // Bars start at zero so differences are not exaggerated; the axis only
    // extends below zero when the data does.
    yAxis: { type: 'value', name: '°C', scale: false, min: axisMin, max: axisMax },
    series: [
      {
        name: 'Temperature (°C)',
        type: 'bar',
        data: data.map((datum) => datum.celsius),
        itemStyle: { color: '#0f766e' },
        label: { show: true, position: 'top', formatter: '{c} °C' },
      },
    ],
    aria: {
      enabled: true,
      description: `Bar chart of temperature summary in degrees Celsius. ${data
        .map((datum) => `${datum.label}: ${datum.celsius}`)
        .join('. ')}. ${modeSubtext(mode)}.`,
    },
  };
}
