import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { HttpErrorResponse, HttpHeaders, HttpResponse } from '@angular/common/http';
import { Observable, of, throwError } from 'rxjs';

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
    heatThresholds: { moderateCelsius: 30, highCelsius: 33, veryHighCelsius: 36 },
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

beforeAll(() => {
  // jsdom has no canvas 2d context, so ECharts animation frames throw
  // uncaught errors once a test runs long enough for them to fire. A
  // no-op context lets the charts render harmlessly; assertions here are
  // about text, not pixels.
  const gradient = { addColorStop: () => undefined };
  const context = new Proxy<Record<string, unknown>>(
    {},
    {
      get: (_target, property) => {
        if (property === 'measureText') {
          return () => ({ width: 0 });
        }
        if (
          property === 'createLinearGradient' ||
          property === 'createRadialGradient' ||
          property === 'createPattern'
        ) {
          return () => gradient;
        }
        return () => undefined;
      },
      set: () => true,
    },
  );
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    context as unknown as CanvasRenderingContext2D,
  );
});

async function renderDetail(analysis: AnalysisResponse) {
  TestBed.resetTestingModule();
  const api = {
    get: vi.fn(() => of(analysis)),
    results: vi.fn(() => of(results)),
    exportAnalysis: vi.fn((_id: string, format: 'csv' | 'json') =>
      of(
        new HttpResponse<Blob>({
          body: new Blob(['export-body']),
          headers: new HttpHeaders({
            'Content-Disposition': `attachment; filename="server-export.${format}"`,
          }),
        }),
      ),
    ),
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
    const { fixture, api, element } = await renderDetail(succeeded);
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
    expect(text).toContain('33 °C to below 36 °C');
    expect(text).not.toContain('thresholds were not recorded');
    expect(text).toContain('Provenance');
    expect(text).not.toContain('Method');
    // Provenance facts are stated once, not repeated in a summary line.
    expect(text.split('open-meteo')).toHaveLength(2);
    expect(api.results).toHaveBeenCalledTimes(1);
    expect(api.get).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('shows the safe failure message and does not fetch results', async () => {
    const failed: AnalysisResponse = {
      ...succeeded,
      status: 'failed',
      stage: 'failed',
      errorCode: 'PROVIDER_UNAVAILABLE',
      errorMessage: 'The weather provider could not be reached.',
    };
    const { fixture, api, element } = await renderDetail(failed);
    const text = element.textContent ?? '';
    expect(text).toContain('This analysis failed.');
    expect(text).toContain('The weather provider could not be reached.');
    expect(text).not.toContain('Download CSV');
    expect(api.results).not.toHaveBeenCalled();
    fixture.destroy();
  });

  it('shows bands by name only when thresholds were not recorded', async () => {
    TestBed.resetTestingModule();
    const olderResults: AnalysisResultsResponse = {
      ...results,
      statistics: { ...results.statistics, heatThresholds: null },
    };
    const api = {
      get: vi.fn(() => of(succeeded)),
      results: vi.fn(() => of(olderResults)),
    };
    await TestBed.configureTestingModule({
      imports: [AnalysisDetailComponent],
      providers: [provideRouter([]), { provide: AnalysesApiService, useValue: api }],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisDetailComponent);
    fixture.componentRef.setInput('analysisId', succeeded.id);
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 20));
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('thresholds were not recorded for this older analysis');
    expect(text).toContain('thresholds not recorded');
    expect(text).not.toContain('33 °C to below 36 °C');
    fixture.destroy();
  });

  it('keeps the last known status, labelled stale, when polling fails permanently', async () => {
    TestBed.resetTestingModule();
    const running: AnalysisResponse = { ...succeeded, status: 'running', stage: 'fetching' };
    let calls = 0;
    const api = {
      get: vi.fn((): Observable<AnalysisResponse> => {
        calls += 1;
        return calls === 1 ? of(running) : throwError(() => new HttpErrorResponse({ status: 404 }));
      }),
      results: vi.fn(() => of(results)),
    };
    await TestBed.configureTestingModule({
      imports: [AnalysisDetailComponent],
      providers: [provideRouter([]), { provide: AnalysesApiService, useValue: api }],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisDetailComponent);
    fixture.componentRef.setInput('analysisId', running.id);
    fixture.detectChanges();
    await new Promise((resolve) => setTimeout(resolve, 20));
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent ?? '').toContain(
      'checking for updates',
    );
    // Real timers: the next poll is due one interval (2s) after the first
    // response and fails permanently. Fake timers would flush chart
    // animation frames from earlier tests into jsdom's canvas.
    await new Promise((resolve) => setTimeout(resolve, 2200));
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Status checks stopped');
    expect(text).toContain('may be out of date');
    expect(text).not.toContain('checking for updates');
    expect(text).not.toContain('Could not load this analysis');
    expect(calls).toBe(2);
    fixture.destroy();
  });

  it('downloads CSV and JSON exports using the server filename', async () => {
    URL.createObjectURL = vi.fn(() => 'blob:export-url');
    URL.revokeObjectURL = vi.fn();
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);
    const { fixture, api, element } = await renderDetail(succeeded);
    const buttons = [...element.querySelectorAll('button')];
    const csvButton = buttons.find((button) => button.textContent?.trim() === 'Download CSV');
    const jsonButton = buttons.find((button) => button.textContent?.trim() === 'Download JSON');
    expect(csvButton).toBeDefined();
    expect(jsonButton).toBeDefined();

    csvButton?.click();
    fixture.detectChanges();
    expect(api.exportAnalysis).toHaveBeenCalledWith('analysis-1', 'csv');
    expect(click).toHaveBeenCalledTimes(1);
    expect((click.mock.instances[0] as HTMLAnchorElement).download).toBe('server-export.csv');

    jsonButton?.click();
    fixture.detectChanges();
    expect(api.exportAnalysis).toHaveBeenCalledWith('analysis-1', 'json');
    expect(click).toHaveBeenCalledTimes(2);
    expect((click.mock.instances[1] as HTMLAnchorElement).download).toBe('server-export.json');
    click.mockRestore();
    fixture.destroy();
  });

  it('shows the server message when an export fails', async () => {
    const { fixture, api, element } = await renderDetail(succeeded);
    api.exportAnalysis.mockReturnValue(
      throwError(
        () =>
          new HttpErrorResponse({
            status: 409,
            error: new Blob(
              [
                JSON.stringify({
                  success: false,
                  error: { code: 'CONFLICT', message: 'Export is not ready yet.' },
                }),
              ],
              { type: 'application/json' },
            ),
          }),
      ),
    );
    const csvButton = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Download CSV',
    );
    csvButton?.click();
    // The blob error body is read asynchronously before the message shows.
    await new Promise((resolve) => setTimeout(resolve, 20));
    fixture.detectChanges();
    expect(element.textContent).toContain('Export is not ready yet.');
    expect(csvButton?.disabled).toBe(false);
    fixture.destroy();
  });
});
