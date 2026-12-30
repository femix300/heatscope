import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { Observable, Subject, of, throwError } from 'rxjs';

import type { AnalysisCreate, AnalysisResponse, AreaResponse } from '../../api/generated/types.gen';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { AnalysisSubmitComponent } from './analysis-submit.component';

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

const created: AnalysisResponse = {
  id: 'analysis-9',
  areaId: 'area-1',
  name: 'December heat',
  status: 'queued',
  stage: 'queued',
  dataMode: 'hybrid',
  startDate: '2026-12-16',
  endDate: '2026-12-22',
  resolutionMeters: 500,
  retryCount: 0,
  errorCode: null,
  errorMessage: null,
  createdAt: '2026-12-29T08:00:00Z',
  startedAt: null,
  completedAt: null,
  updatedAt: '2026-12-29T08:00:00Z',
};

function page<T>(items: T[]): Page<T> {
  return { items, pagination: { page: 1, limit: 100, total: items.length, totalPages: 1 } };
}

async function renderSubmit(
  submit: (payload: AnalysisCreate, key: string) => Observable<AnalysisResponse>,
) {
  TestBed.resetTestingModule();
  const navigate = vi.fn(() => Promise.resolve(true));
  await TestBed.configureTestingModule({
    imports: [AnalysisSubmitComponent],
    providers: [
      {
        provide: ActivatedRoute,
        useValue: { snapshot: { queryParamMap: convertToParamMap({ areaId: 'area-1' }) } },
      },
      { provide: Router, useValue: { navigate } },
      { provide: AreasApiService, useValue: { list: () => of(page([area])) } },
      { provide: AnalysesApiService, useValue: { submit: vi.fn(submit) } },
    ],
  }).compileComponents();
  const fixture = TestBed.createComponent(AnalysisSubmitComponent);
  fixture.detectChanges();
  return { fixture, navigate, element: fixture.nativeElement as HTMLElement };
}

function setName(element: HTMLElement, value: string): void {
  const input = element.querySelector<HTMLInputElement>('#analysis-name');
  if (!input) {
    throw new Error('name input missing');
  }
  input.value = value;
  input.dispatchEvent(new Event('input'));
}

function submitForm(element: HTMLElement): void {
  element.querySelector('form')?.dispatchEvent(new Event('submit'));
}

describe('AnalysisSubmitComponent', () => {
  it('preselects the area from the query parameter and navigates on success', async () => {
    const calls: { payload: AnalysisCreate; key: string }[] = [];
    const { fixture, navigate, element } = await renderSubmit((payload, key) => {
      calls.push({ payload, key });
      return of(created);
    });

    expect(element.querySelector<HTMLSelectElement>('#analysis-area')?.value).toBe('area-1');
    setName(element, '  December heat  ');
    fixture.detectChanges();
    submitForm(element);

    expect(calls).toHaveLength(1);
    expect(calls[0]?.payload.name).toBe('December heat');
    expect(calls[0]?.payload.dataMode).toBe('hybrid');
    expect(calls[0]?.key).toBeTruthy();
    expect(navigate).toHaveBeenCalledWith(['/analyses', 'analysis-9']);
  });

  it('prevents a double submit while a submission is in flight', async () => {
    const pending = new Subject<AnalysisResponse>();
    let calls = 0;
    const { fixture, element } = await renderSubmit(() => {
      calls += 1;
      return pending.asObservable();
    });
    setName(element, 'December heat');
    fixture.detectChanges();
    submitForm(element);
    submitForm(element);
    expect(calls).toBe(1);
  });

  it('disables cancel, navigation, and the form while a submission is in flight', async () => {
    const pending = new Subject<AnalysisResponse>();
    const { fixture, element } = await renderSubmit(() => pending.asObservable());
    setName(element, 'December heat');
    fixture.detectChanges();
    submitForm(element);
    fixture.detectChanges();

    const links = [...element.querySelectorAll('a')].map((link) => link.textContent?.trim());
    expect(links).not.toContain('Cancel');
    expect(links).not.toContain('All analyses');
    expect(element.textContent ?? '').toContain('Cancel');
    expect(element.querySelector('[aria-disabled="true"]')).not.toBeNull();
    expect(element.querySelector<HTMLInputElement>('#analysis-name')?.disabled).toBe(true);
    expect(element.querySelector<HTMLSelectElement>('#analysis-area')?.disabled).toBe(true);
    expect(fixture.componentInstance.canLeave()).toBe(false);

    pending.error(new Error('down'));
    fixture.detectChanges();
    const linksAfter = [...element.querySelectorAll('a')].map((link) => link.textContent?.trim());
    expect(linksAfter).toContain('Cancel');
    expect(element.querySelector<HTMLInputElement>('#analysis-name')?.disabled).toBe(false);
    expect(fixture.componentInstance.canLeave()).toBe(true);
  });

  it('reuses the idempotency key on retry and regenerates it after an edit', async () => {
    const keys: string[] = [];
    const { fixture, element } = await renderSubmit((_payload, key) => {
      keys.push(key);
      return throwError(
        () =>
          new HttpErrorResponse({
            status: 503,
            error: {
              success: false,
              error: { code: 'INTERNAL_ERROR', message: 'Try again shortly.' },
              meta: { requestId: 'req-1', timestamp: '2026-12-29T08:00:00Z' },
            },
          }),
      );
    });
    setName(element, 'December heat');
    fixture.detectChanges();
    submitForm(element);
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain('Try again shortly.');
    submitForm(element);
    setName(element, 'January heat');
    fixture.detectChanges();
    submitForm(element);
    // Editing back to the original payload reuses its original key.
    setName(element, 'December heat');
    fixture.detectChanges();
    submitForm(element);

    expect(keys).toHaveLength(4);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
    expect(keys[3]).toBe(keys[0]);
  });
});
