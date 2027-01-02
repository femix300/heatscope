import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import type {
  AnalysisResponse,
  AnalysisResultsResponse,
  AreaResponse,
} from '../../api/generated/types.gen';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { AuthService } from '../../core/auth.service';
import { MonitoringApiService, UnreadAlertsState } from '../monitoring/monitoring-api.service';
import { DashboardComponent } from './dashboard.component';

function page<T>(items: T[], total: number): Page<T> {
  return { items, pagination: { page: 1, limit: items.length || 1, total, totalPages: 1 } };
}

const area: AreaResponse = {
  id: 'area-1',
  name: 'Shomolu',
  areaKm2: 4.25,
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [3.38, 6.53],
        [3.4, 6.53],
        [3.4, 6.55],
        [3.38, 6.53],
      ],
    ],
  },
  createdAt: '2026-12-28T08:00:00Z',
  updatedAt: '2026-12-28T08:00:00Z',
};

const analysis: AnalysisResponse = {
  id: 'analysis-1',
  areaId: 'area-1',
  name: 'December heat',
  status: 'succeeded',
  stage: 'completed',
  dataMode: 'hybrid',
  startDate: '2026-12-16',
  endDate: '2026-12-22',
  resolutionMeters: 500,
  retryCount: 0,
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
  heatmap: { type: 'FeatureCollection', features: [] },
};

async function renderDashboard(areas: AreaResponse[], analyses: AnalysisResponse[]) {
  TestBed.resetTestingModule();
  const analysesApi = {
    list: vi.fn((query: { status?: string; sort?: string }) =>
      of(
        page(
          query.sort === '-createdAt' && query.status === 'succeeded'
            ? analyses.slice(0, 1)
            : analyses,
          query.status === 'succeeded' ? 3 : query.status ? 1 : 7,
        ),
      ),
    ),
    results: vi.fn(() => of(results)),
  };
  const areasApi = { list: vi.fn(() => of(page(areas, areas.length))) };
  const monitoringApi = { unreadCount: vi.fn(() => of(3)) };
  const user = signal<{ id: string; displayName: string; email: string } | null>({
    id: 'user-1',
    displayName: 'Peter',
    email: 'peter@example.com',
  });
  await TestBed.configureTestingModule({
    imports: [DashboardComponent],
    providers: [
      provideRouter([]),
      { provide: AreasApiService, useValue: areasApi },
      { provide: AnalysesApiService, useValue: analysesApi },
      {
        provide: MonitoringApiService,
        useValue: monitoringApi,
      },
      { provide: UnreadAlertsState, useValue: { count: signal(3), set: vi.fn() } },
      { provide: AuthService, useValue: { user } },
    ],
  }).compileComponents();
  const fixture = TestBed.createComponent(DashboardComponent);
  fixture.detectChanges();
  return { fixture, user, areasApi, analysesApi, monitoringApi };
}

describe('DashboardComponent', () => {
  it('shows counts, recent items, and synthetic labelling', async () => {
    const { fixture } = await renderDashboard([area], [analysis]);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Shomolu');
    expect(text).toContain('December heat');
    expect(text).toContain('Hybrid: real baseline + synthetic variation');
    expect(text).not.toContain('Queued or running');
    expect(text).not.toContain('Heat bands by cell mean temperature');
    expect(text).toContain('Unread alerts');
    expect(text).toContain('2');
    expect(text).toContain('Latest analysis');
    expect(text).toContain('32.4');
    expect(text).toContain('Area-weighted mean temperature');
    expect(text).toContain('View full provenance');
    // Counts live in the recent-section headers, not a separate banner.
    expect(text).toContain('1 total');
    expect(text).toContain('7 total');
    expect(text).toContain('Unread alerts: 3');
    expect(text).not.toContain('Overview');
    expect(text).not.toContain('Method');
    // The hero states its data mode once, in the provenance line.
    expect(text.split('Hybrid: real baseline + synthetic variation')).toHaveLength(2);
  });

  it('only requests data the dashboard renders', async () => {
    const { analysesApi, monitoringApi } = await renderDashboard([area], [analysis]);
    // Recent list plus latest-succeeded hero lookup; no status-count calls.
    expect(analysesApi.list).toHaveBeenCalledTimes(2);
    expect(monitoringApi.unreadCount).toHaveBeenCalledTimes(1);
  });

  it('shows empty states with creation links', async () => {
    const { fixture } = await renderDashboard([], []);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('No areas yet');
    expect(text).toContain('No analyses yet');
  });

  it('shows the hero empty state and fetches no results without a completed analysis', async () => {
    const { fixture, analysesApi } = await renderDashboard([], []);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('No completed analysis yet');
    expect(analysesApi.results).not.toHaveBeenCalled();
  });

  it('reloads for the new user when the signed-in identity changes', async () => {
    const { fixture, user, areasApi } = await renderDashboard([area], [analysis]);
    const callsBefore = areasApi.list.mock.calls.length;
    areasApi.list.mockReturnValue(of(page([], 0)));

    user.set({ id: 'user-2', displayName: 'Bola', email: 'bola@example.com' });
    fixture.detectChanges();

    expect(areasApi.list.mock.calls.length).toBeGreaterThan(callsBefore);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Signed in as Bola');
    expect(text).not.toContain('Shomolu');
    expect(text).toContain('No areas yet');
  });
});
