import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import type { AnalysisResponse, AnalysisResultsResponse } from '../../api/generated/types.gen';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AnalysisDetailComponent } from './analysis-detail.component';

const succeeded: AnalysisResponse = {
  id: 'analysis-1',
  areaId: 'area-1',
  name: 'December heat',
  status: 'succeeded',
  stage: 'completed',
  dataMode: 'hybrid',
  startDate: '2026-12-16',
  endDate: '2026-12-22',
  resolutionMeters: 500,
  retryCount: 1,
  errorCode: null,
  errorMessage: null,
  createdAt: '2026-12-29T08:00:00Z',
  startedAt: '2026-12-29T08:01:00Z',
  completedAt: '2026-12-29T08:02:00Z',
  updatedAt: '2026-12-29T08:02:00Z',
};

const results: AnalysisResultsResponse = {
  analysisId: 'analysis-1',
  status: 'succeeded',
  dataMode: 'hybrid',
  statistics: {
    meanCelsius: 32.4,
    minCelsius: 28.1,
    maxCelsius: 37.9,
    cellCount: 42,
    bandCounts: { low: 5, moderate: 12, high: 17, veryHigh: 8 },
  },
  provenance: {
    provider: 'open-meteo',
    dataset: 'era5',
    dataMode: 'hybrid',
    startDate: '2026-12-16',
    endDate: '2026-12-22',
    retrievedAt: '2026-12-29T08:01:30Z',
    containsSynthetic: true,
    sourceResolutionMeters: 9000,
    syntheticSeed: 1234,
    syntheticVersion: 2,
    attribution: 'Weather data by Open-Meteo',
    cacheHit: true,
    observationCount: 168,
  },
  heatmap: {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [3.38, 6.53],
              [3.39, 6.53],
              [3.39, 6.54],
              [3.38, 6.53],
            ],
          ],
        },
        properties: {
          cellIndex: 0,
          row: 1,
          column: 2,
          centerLatitude: 6.535,
          centerLongitude: 3.385,
          meanCelsius: 34.2,
          minCelsius: 31.5,
          maxCelsius: 36.7,
          heatBand: 'high',
          containsSynthetic: true,
          areaKm2: 0.25,
        },
      },
    ],
  },
};

async function renderDetail(analysis: AnalysisResponse) {
  TestBed.resetTestingModule();
  const api = {
    get: vi.fn(() => of(analysis)),
    results: vi.fn(() => of(results)),
  };
  await TestBed.configureTestingModule({
    imports: [AnalysisDetailComponent],
    providers: [provideRouter([]), { provide: AnalysesApiService, useValue: api }],
  }).compileComponents();
  const fixture = TestBed.createComponent(AnalysisDetailComponent);
  fixture.componentRef.setInput('analysisId', analysis.id);
  fixture.detectChanges();
  // Polling starts on a zero-delay timer.
  await new Promise((resolve) => setTimeout(resolve, 20));
  fixture.detectChanges();
  return { fixture, api, element: fixture.nativeElement as HTMLElement };
}

describe('AnalysisDetailComponent', () => {
  it('shows the hybrid banner, statistics, band counts, and provenance', async () => {
    const { api, element } = await renderDetail(succeeded);
    const text = element.textContent ?? '';
    expect(text).toContain('Hybrid data.');
    expect(text).toContain('area-weighted');
    expect(text).toContain('32.4 °C');
    expect(text).toContain('Counts are numbers of cells, not shares of the area.');
    expect(text).toContain('Very high');
    expect(text).toContain('open-meteo');
    expect(text).toContain('Synthetic seed');
    expect(text).toContain('1234');
    expect(text).toContain('Heat bands by cell mean temperature');
    expect(api.results).toHaveBeenCalledTimes(1);
    expect(api.get).toHaveBeenCalledTimes(1);
  });

  it('shows the safe failure message and does not fetch results', async () => {
    const failed: AnalysisResponse = {
      ...succeeded,
      status: 'failed',
      stage: 'failed',
      errorCode: 'PROVIDER_UNAVAILABLE',
      errorMessage: 'The weather provider could not be reached.',
    };
    const { api, element } = await renderDetail(failed);
    const text = element.textContent ?? '';
    expect(text).toContain('This analysis failed.');
    expect(text).toContain('The weather provider could not be reached.');
    expect(api.results).not.toHaveBeenCalled();
  });
});
