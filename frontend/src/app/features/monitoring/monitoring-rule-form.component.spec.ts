import { HttpErrorResponse } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, Router, convertToParamMap } from '@angular/router';
import { Observable, Subject, of, throwError } from 'rxjs';

import type { AreaResponse } from '../../api/generated/types.gen';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { MonitoringApiService } from './monitoring-api.service';
import { MonitoringRuleFormComponent } from './monitoring-rule-form.component';
import type { MonitoringRule, MonitoringRuleWrite } from './monitoring.models';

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

const createdRule: MonitoringRule = {
  id: 'rule-1',
  name: 'Shomolu heat watch',
  areaId: 'area-1',
  areaName: 'Shomolu',
  metric: 'mean_temperature',
  operator: 'gt',
  thresholdCelsius: 33,
  windowDays: 7,
  dataMode: 'hybrid',
  resolutionMeters: 500,
  cooldownMinutes: 360,
  isActive: true,
  lastEvaluatedAt: null,
  lastObservedValueCelsius: null,
  lastWindowStart: null,
  lastWindowEnd: null,
  lastConditionMet: null,
  lastAlertAt: null,
  createdAt: '2026-12-31T08:00:00Z',
  updatedAt: '2026-12-31T08:00:00Z',
};

function page<T>(items: T[]): Page<T> {
  return { items, pagination: { page: 1, limit: 100, total: items.length, totalPages: 1 } };
}

async function renderForm(
  createRule: (payload: MonitoringRuleWrite) => Observable<MonitoringRule>,
  options: { areaId?: string; areas?: AreaResponse[] } = {},
) {
  TestBed.resetTestingModule();
  const navigate = vi.fn(() => Promise.resolve(true));
  await TestBed.configureTestingModule({
    imports: [MonitoringRuleFormComponent],
    providers: [
      {
        provide: ActivatedRoute,
        useValue: {
          snapshot: { queryParamMap: convertToParamMap({ areaId: options.areaId ?? 'area-1' }) },
          paramMap: of(convertToParamMap({})),
        },
      },
      { provide: Router, useValue: { navigate } },
      { provide: AreasApiService, useValue: { list: () => of(page(options.areas ?? [area])) } },
      {
        provide: MonitoringApiService,
        useValue: { createRule: vi.fn(createRule), getRule: vi.fn(), updateRule: vi.fn() },
      },
    ],
  }).compileComponents();
  const fixture = TestBed.createComponent(MonitoringRuleFormComponent);
  fixture.detectChanges();
  return { fixture, navigate, element: fixture.nativeElement as HTMLElement };
}

function setInput(element: HTMLElement, selector: string, value: string): void {
  const input = element.querySelector<HTMLInputElement>(selector);
  if (!input) {
    throw new Error(`${selector} missing`);
  }
  input.value = value;
  input.dispatchEvent(new Event('input'));
}

describe('MonitoringRuleFormComponent', () => {
  it('preselects the area, previews the condition, and submits defaults', async () => {
    const calls: MonitoringRuleWrite[] = [];
    const { fixture, navigate, element } = await renderForm((payload) => {
      calls.push(payload);
      return of(createdRule);
    });

    expect(element.querySelector<HTMLSelectElement>('#rule-area')?.value).toBe('area-1');
    setInput(element, '#rule-name', '  Shomolu heat watch  ');
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain(
      'Mean temperature is above 33.0 °C over the latest 7 days in Shomolu',
    );
    expect(element.textContent ?? '').toContain('not live satellite data');

    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(calls).toHaveLength(1);
    expect(calls[0]).toEqual({
      name: 'Shomolu heat watch',
      areaId: 'area-1',
      metric: 'mean_temperature',
      operator: 'gt',
      thresholdCelsius: 33,
      windowDays: 7,
      dataMode: 'hybrid',
      resolutionMeters: 500,
      cooldownMinutes: 360,
      isActive: true,
    });
    expect(navigate).toHaveBeenCalledWith(['/monitoring'], {
      queryParams: { notice: 'rule-created' },
    });
  });

  it('blocks invalid thresholds and windows before submitting', async () => {
    let calls = 0;
    const { fixture, element } = await renderForm(() => {
      calls += 1;
      return of(createdRule);
    });
    setInput(element, '#rule-name', 'Heat watch');
    setInput(element, '#rule-threshold', '99');
    setInput(element, '#rule-window', '0');
    fixture.detectChanges();
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(calls).toBe(0);
    expect(element.textContent ?? '').toContain('Use between -20 and 60 °C.');
    expect(element.textContent ?? '').toContain('Use between 1 and 31 days.');
  });

  it('maps server field errors onto controls', async () => {
    const { fixture, element } = await renderForm(() =>
      throwError(
        () =>
          new HttpErrorResponse({
            status: 400,
            error: {
              success: false,
              error: {
                code: 'VALIDATION_ERROR',
                message: 'Validation failed.',
                details: [{ field: 'thresholdCelsius', issue: 'Threshold is too high.' }],
              },
              meta: { requestId: 'req-1', timestamp: '2026-12-31T08:00:00Z' },
            },
          }),
      ),
    );
    setInput(element, '#rule-name', 'Heat watch');
    fixture.detectChanges();
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(element.textContent ?? '').toContain('Threshold is too high.');
    // The form is unlocked again and the server error survived re-enabling.
    expect(element.querySelector<HTMLInputElement>('#rule-name')?.disabled).toBe(false);
    const threshold = element.querySelector<HTMLInputElement>('#rule-threshold');
    expect(threshold?.getAttribute('aria-describedby')).toContain('rule-threshold-error');
  });

  it('locks the form while saving and blocks leaving until it settles', async () => {
    const pending = new Subject<MonitoringRule>();
    const { fixture, navigate, element } = await renderForm(() => pending.asObservable());
    setInput(element, '#rule-name', 'Heat watch');
    fixture.detectChanges();
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(element.querySelector<HTMLInputElement>('#rule-name')?.disabled).toBe(true);
    expect(element.querySelector<HTMLSelectElement>('#rule-area')?.disabled).toBe(true);
    expect(fixture.componentInstance.canLeave()).toBe(false);

    pending.next(createdRule);
    pending.complete();
    fixture.detectChanges();
    expect(fixture.componentInstance.canLeave()).toBe(true);
    expect(navigate).toHaveBeenCalledWith(['/monitoring'], {
      queryParams: { notice: 'rule-created' },
    });
  });

  it('clears a bogus linked area instead of offering a phantom option', async () => {
    const { element } = await renderForm(() => of(createdRule), { areaId: 'bogus-area' });
    const select = element.querySelector<HTMLSelectElement>('#rule-area');
    expect(select?.value).toBe('');
    expect([...(select?.options ?? [])].map((option) => option.textContent?.trim())).not.toContain(
      'Selected area',
    );
    expect(element.textContent ?? '').toContain('The linked area was not found.');
  });

  it('rejects control characters in the rule name', async () => {
    let calls = 0;
    const { fixture, element } = await renderForm(() => {
      calls += 1;
      return of(createdRule);
    });
    setInput(element, '#rule-name', 'Heat\u0007watch');
    fixture.detectChanges();
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(calls).toBe(0);
    expect(element.textContent ?? '').toContain('Remove control characters from the name.');
  });
});
