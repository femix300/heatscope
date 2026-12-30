import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, throwError } from 'rxjs';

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
        {
          provide: AreasApiService,
          useValue: { list: () => of(page([area], 150)), get: () => of(area) },
        },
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
    expect(text).toContain('later in the alphabet');
    expect(text).not.toContain('older areas are not in this filter');
    expect(text).toContain('newest first');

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

  it('describes the actual sort in the header', async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [AnalysisListComponent],
      providers: [
        provideRouter([]),
        { provide: AnalysesApiService, useValue: { list: () => of(page([analysis])) } },
        {
          provide: AreasApiService,
          useValue: { list: () => of(page([area])), get: () => of(area) },
        },
      ],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisListComponent);
    fixture.detectChanges();
    const element = fixture.nativeElement as HTMLElement;
    const select = element.querySelector<HTMLSelectElement>('#sort-select');
    if (select) {
      select.value = 'name';
      select.dispatchEvent(new Event('change'));
    }
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain('sorted by name, A to Z');
    expect(element.textContent ?? '').not.toContain('newest first');
  });

  it('fetches the name of an area beyond the filter list', async () => {
    TestBed.resetTestingModule();
    const farArea: AreaResponse = { ...area, id: 'area-150', name: 'Zaria study area' };
    const get = vi.fn((areaId: string) => of(areaId === farArea.id ? farArea : area));
    await TestBed.configureTestingModule({
      imports: [AnalysisListComponent],
      providers: [
        provideRouter([]),
        {
          provide: AnalysesApiService,
          useValue: { list: () => of(page([{ ...analysis, areaId: farArea.id }])) },
        },
        {
          provide: AreasApiService,
          useValue: { list: () => of(page([area], 150)), get },
        },
      ],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisListComponent);
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(get).toHaveBeenCalledWith('area-150');
    expect(text).toContain('Zaria study area');
    expect(text).not.toContain('Area not in filter list');
  });

  it('labels an unresolvable area unavailable instead of mislabelling it', async () => {
    TestBed.resetTestingModule();
    await TestBed.configureTestingModule({
      imports: [AnalysisListComponent],
      providers: [
        provideRouter([]),
        {
          provide: AnalysesApiService,
          useValue: { list: () => of(page([{ ...analysis, areaId: 'area-gone' }])) },
        },
        {
          provide: AreasApiService,
          useValue: {
            list: () => of(page([area], 150)),
            get: () => throwError(() => new Error('gone')),
          },
        },
      ],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisListComponent);
    fixture.detectChanges();
    const text = (fixture.nativeElement as HTMLElement).textContent ?? '';
    expect(text).toContain('Area unavailable');
  });

  it('steps back when the current page empties instead of stranding the user', async () => {
    TestBed.resetTestingModule();
    const queries: AnalysisListQuery[] = [];
    const analysesApi = {
      list: vi.fn((query: AnalysisListQuery) => {
        queries.push(query);
        if (query.page === 2) {
          return of({
            items: [],
            pagination: { page: 2, limit: 20, total: 21, totalPages: 2 },
          });
        }
        return of({
          items: [analysis],
          pagination: { page: 1, limit: 20, total: 21, totalPages: 2 },
        });
      }),
    };
    await TestBed.configureTestingModule({
      imports: [AnalysisListComponent],
      providers: [
        provideRouter([]),
        { provide: AnalysesApiService, useValue: analysesApi },
        {
          provide: AreasApiService,
          useValue: { list: () => of(page([area])), get: () => of(area) },
        },
      ],
    }).compileComponents();
    const fixture = TestBed.createComponent(AnalysisListComponent);
    fixture.detectChanges();
    const element = fixture.nativeElement as HTMLElement;
    const next = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Next',
    );
    next?.click();
    fixture.detectChanges();
    // Page 2 came back empty with 21 total, so the list refetched page 1.
    expect(queries.map((query) => query.page)).toEqual([1, 2, 1]);
    expect(element.textContent ?? '').toContain('December heat');
    expect(element.textContent ?? '').not.toContain('No analyses yet');
  });
});
