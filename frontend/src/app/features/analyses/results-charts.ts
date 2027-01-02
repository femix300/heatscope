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

// Canvas cannot read CSS variables, so chart colours mirror the dark tokens.
const CHART_TEXT = '#f0f0f0';
const CHART_MUTED = '#b8b8b8';
const CHART_GRID = '#2a2a2a';
const CHART_MONO = "'IBM Plex Mono', ui-monospace, monospace";

function chartTitle(text: string, mode: DataMode) {
  return {
    text,
    subtext: modeSubtext(mode),
    left: 'left' as const,
    textStyle: { color: CHART_TEXT, fontSize: 15, fontWeight: 600 as const },
    subtextStyle: { color: CHART_MUTED, fontFamily: CHART_MONO, fontSize: 11 },
  };
}

function chartTooltip() {
  return {
    trigger: 'axis' as const,
    axisPointer: { type: 'shadow' as const },
    backgroundColor: '#1c1c1c',
    borderColor: CHART_GRID,
    textStyle: { color: CHART_TEXT, fontFamily: CHART_MONO },
  };
}

function categoryAxis(data: string[], rotate = 0) {
  return {
    type: 'category' as const,
    data,
    axisLabel: { interval: 0, rotate, color: CHART_MUTED, fontFamily: CHART_MONO, fontSize: 11 },
    axisLine: { lineStyle: { color: CHART_GRID } },
    axisTick: { lineStyle: { color: CHART_GRID } },
  };
}

function valueAxis(extra: Record<string, unknown>) {
  return {
    type: 'value' as const,
    ...extra,
    nameTextStyle: { color: CHART_MUTED, fontFamily: CHART_MONO, fontSize: 11 },
    axisLabel: { color: CHART_MUTED, fontFamily: CHART_MONO, fontSize: 11 },
    splitLine: { lineStyle: { color: CHART_GRID } },
  };
}

const barLabel = {
  show: true,
  position: 'top' as const,
  color: CHART_TEXT,
  fontFamily: CHART_MONO,
  fontSize: 11,
};

export function bandCountsOption(
  statistics: AnalysisStatistics,
  mode: DataMode,
): EChartsCoreOption {
  const data = bandCountData(statistics);
  return {
    animationDuration: 400,
    title: chartTitle('Cells per heat band', mode),
    tooltip: chartTooltip(),
    grid: { left: 48, right: 16, top: 72, bottom: 64 },
    xAxis: categoryAxis(data.map((datum) => datum.label)),
    yAxis: valueAxis({ name: 'Cells', minInterval: 1 }),
    series: [
      {
        name: 'Cell count',
        type: 'bar',
        data: data.map((datum) => ({
          value: datum.count,
          itemStyle: { color: datum.color, borderRadius: [4, 4, 0, 0] },
        })),
        label: barLabel,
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
    animationDuration: 400,
    title: chartTitle('Temperature summary (°C)', mode),
    tooltip: chartTooltip(),
    grid: { left: 48, right: 16, top: 72, bottom: 72 },
    xAxis: categoryAxis(data.map((datum) => datum.label)),
    // Bars start at zero so differences are not exaggerated; the axis only
    // extends below zero when the data does.
    yAxis: valueAxis({ name: '°C', scale: false, min: axisMin, max: axisMax }),
    series: [
      {
        name: 'Temperature (°C)',
        type: 'bar',
        data: data.map((datum) => datum.celsius),
        itemStyle: { color: '#e8ff47', borderRadius: [4, 4, 0, 0] },
        label: { ...barLabel, formatter: '{c} °C' },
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
