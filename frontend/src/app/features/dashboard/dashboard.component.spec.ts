import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import type { AnalysisResponse, AreaResponse } from '../../api/generated/types.gen';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { AuthService } from '../../core/auth.service';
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

async function renderDashboard(areas: AreaResponse[], analyses: AnalysisResponse[]) {
  TestBed.resetTestingModule();
  const analysesApi = {
    list: vi.fn((query: { status?: string }) =>
      of(page(analyses, query.status === 'succeeded' ? 3 : query.status ? 1 : 7)),
    ),
  };
  await TestBed.configureTestingModule({
    imports: [DashboardComponent],
    providers: [
      provideRouter([]),
      { provide: AreasApiService, useValue: { list: () => of(page(areas, areas.length)) } },
      { provide: AnalysesApiService, useValue: analysesApi },
      {
        provide: AuthService,
        useValue: { user: signal({ displayName: 'Peter', email: 'peter@example.com' }) },
      },
    ],
  }).compileComponents();
  const fixture = TestBed.createComponent(DashboardComponent);
  fixture.detectChanges();
  return fixture;
}

describe('DashboardComponent', () => {
  it('shows counts, recent items, and synthetic labelling', async () => {
    const fixture = await renderDashboard([area], [analysis]);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Shomolu');
    expect(text).toContain('December heat');
    expect(text).toContain('Hybrid: real baseline + synthetic variation');
    expect(text).toContain('Queued or running');
    expect(text).toContain('2');
  });

  it('shows empty states with creation links', async () => {
    const fixture = await renderDashboard([], []);
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('No areas yet');
    expect(text).toContain('No analyses yet');
  });
});
