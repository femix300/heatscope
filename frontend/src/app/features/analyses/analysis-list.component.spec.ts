import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of } from 'rxjs';

import type { AnalysisResponse, AreaResponse } from '../../api/generated/types.gen';
import { AnalysesApiService, AnalysisListQuery } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { AnalysisListComponent } from './analysis-list.component';

function page<T>(items: T[], total = items.length): Page<T> {
  return { items, pagination: { page: 1, limit: 20, total, totalPages: total === 0 ? 0 : 1 } };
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
  status: 'running',
  stage: 'fetching',
  dataMode: 'synthetic',
  startDate: '2026-12-16',
  endDate: '2026-12-22',
  resolutionMeters: 250,
  retryCount: 1,
  errorCode: null,
  errorMessage: null,
  createdAt: '2026-12-29T08:00:00Z',
  startedAt: '2026-12-29T08:01:00Z',
  completedAt: null,
  updatedAt: '2026-12-29T08:01:00Z',
};

describe('AnalysisListComponent', () => {
  it('renders history rows and refetches when the status filter changes', async () => {
    TestBed.resetTestingModule();
    const queries: AnalysisListQuery[] = [];
    const analysesApi = {
      list: vi.fn((query: AnalysisListQuery) => {
        queries.push(query);
        return of(page(query.status === 'failed' ? [] : [analysis]));
      }),
    };
    await TestBed.configureTestingModule({
      imports: [AnalysisListComponent],
      providers: [
        provideRouter([]),
        { provide: AnalysesApiService, useValue: analysesApi },
        { provide: AreasApiService, useValue: { list: () => of(page([area], 150)) } },
      ],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisListComponent);
    fixture.detectChanges();
    const element = fixture.nativeElement as HTMLElement;
    const text = element.textContent ?? '';
    expect(text).toContain('December heat');
    expect(text).toContain('Synthetic data');
    expect(text).toContain('Fetching stage');
    expect(text).toContain('Shomolu');
    expect(text).toContain('first 100 areas');

    const select = element.querySelector<HTMLSelectElement>('#status-filter');
    expect(select).not.toBeNull();
    if (select) {
      select.value = 'failed';
      select.dispatchEvent(new Event('change'));
    }
    fixture.detectChanges();
    expect(queries.at(-1)).toMatchObject({ status: 'failed', page: 1, sort: '-createdAt' });
    expect(element.textContent ?? '').toContain('No analyses match these filters');
  });
});
