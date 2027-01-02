import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, Router, convertToParamMap, provideRouter } from '@angular/router';
import { BehaviorSubject, of, throwError } from 'rxjs';
import { HttpErrorResponse } from '@angular/common/http';

import type { Page } from '../../core/api/page';
import { AuthService } from '../../core/auth.service';
import { MonitoringApiService, UnreadAlertsState } from './monitoring-api.service';
import { MonitoringComponent } from './monitoring.component';
import type { MonitoringAlert, MonitoringRule } from './monitoring.models';

const rule: MonitoringRule = {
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
  createdAt: '2026-12-30T08:00:00Z',
  updatedAt: '2026-12-30T08:00:00Z',
};

const alert: MonitoringAlert = {
  id: 'alert-1',
  ruleId: 'rule-1',
  ruleName: 'Shomolu heat watch',
  areaId: 'area-1',
  areaName: 'Shomolu',
  metric: 'mean_temperature',
  operator: 'gt',
  thresholdCelsius: 33,
  observedValueCelsius: 34.2,
  windowStart: '2026-12-17',
  windowEnd: '2026-12-23',
  dataMode: 'hybrid',
  containsSynthetic: true,
  provenance: {
    provider: 'hybrid',
    dataset: 'Open-Meteo Historical Weather API (ERA5) + heatscope-synthetic-v1',
    retrievedAt: '2026-12-30T09:00:00Z',
    containsSynthetic: true,
    attribution: 'Weather data by Open-Meteo.com (CC BY 4.0).',
  },
  message: 'Mean temperature crossed the threshold in Shomolu.',
  isRead: false,
  readAt: null,
  createdAt: '2026-12-30T09:00:00Z',
};

function page<T>(items: T[]): Page<T> {
  return {
    items,
    pagination: { page: 1, limit: 20, total: items.length, totalPages: items.length ? 1 : 0 },
  };
}

async function renderMonitoring(
  rules: MonitoringRule[],
  alerts: MonitoringAlert[],
  evaluationProvenance: Record<string, unknown> | null = {
    provider: 'hybrid',
    dataset: 'Open-Meteo Historical Weather API (ERA5) + heatscope-synthetic-v1',
    retrievedAt: '2026-12-31T08:00:00Z',
    containsSynthetic: true,
    attribution: 'Weather data by Open-Meteo.com (CC BY 4.0).',
  },
) {
  TestBed.resetTestingModule();
  const evaluatedRule: MonitoringRule = {
    ...rule,
    lastEvaluatedAt: '2026-12-31T08:00:00Z',
    lastObservedValueCelsius: 34.2,
    lastWindowStart: '2026-12-17',
    lastWindowEnd: '2026-12-23',
    lastConditionMet: true,
    lastAlertAt: '2026-12-31T08:00:00Z',
  };
  const api = {
    listRules: vi.fn(() => of(page(rules))),
    listAlerts: vi.fn(() => of(page(alerts))),
    evaluateRule: vi.fn(() =>
      of({
        rule: evaluatedRule,
        evaluation: {
          windowStart: '2026-12-17',
          windowEnd: '2026-12-23',
          observedValueCelsius: 34.2,
          conditionMet: true,
          alertCreated: true,
          suppressedReason: 'none' as const,
          alertId: 'alert-1',
          provenance: evaluationProvenance,
        },
      }),
    ),
    updateRule: vi.fn((_id: string, patch: { isActive: boolean }) =>
      of({ ...rule, isActive: patch.isActive }),
    ),
    deleteRule: vi.fn(() => of('Monitoring rule deleted successfully.')),
    markAlertRead: vi.fn(() => of({ ...alert, isRead: true, readAt: '2026-12-31T09:00:00Z' })),
    markAllAlertsRead: vi.fn(() => of({ updatedCount: 1 })),
    unreadCount: vi.fn(() => of(1)),
  };
  const unread = {
    count: signal<number | null>(1),
    refresh: vi.fn(),
    set: vi.fn((count: number) => unread.count.set(count)),
    clear: vi.fn(() => unread.count.set(null)),
  };
  const user = signal<{ id: string } | null>({ id: 'user-1' });
  const navigate = vi.fn(() => Promise.resolve(true));
  const queryParamMap = new BehaviorSubject(convertToParamMap({}));
  const route = { snapshot: { queryParamMap: convertToParamMap({}) }, queryParamMap };
  await TestBed.configureTestingModule({
    imports: [MonitoringComponent],
    providers: [
      provideRouter([]),
      { provide: ActivatedRoute, useValue: route },
      { provide: Router, useValue: { navigate } },
      { provide: AuthService, useValue: { user } },
      { provide: MonitoringApiService, useValue: api },
      { provide: UnreadAlertsState, useValue: unread },
    ],
  }).compileComponents();
  const fixture = TestBed.createComponent(MonitoringComponent);
  fixture.detectChanges();
  return {
    fixture,
    api,
    unread,
    user,
    navigate,
    route,
    queryParamMap,
    element: fixture.nativeElement as HTMLElement,
  };
}

function clickButton(element: HTMLElement, text: string): void {
  const button = [...element.querySelectorAll('button')].find((candidate) =>
    candidate.textContent?.includes(text),
  );
  if (!button) {
    throw new Error(`button containing "${text}" missing`);
  }
  button.click();
}

describe('MonitoringComponent', () => {
  it('shows rule condition, status, honest lag copy, and synthetic labelling', async () => {
    const { element } = await renderMonitoring([rule], [alert]);
    const text = element.textContent ?? '';
    expect(text).toContain('Mean temperature is above 33.0 °C over the latest 7 days in Shomolu');
    expect(text).toContain('Active');
    expect(text).toContain('Hybrid: real baseline + synthetic variation');
    expect(text).toContain('not live satellite data');
    expect(text).toContain('Not evaluated yet');
  });

  it('evaluates now, shows the result, and refreshes alerts and unread count', async () => {
    const { fixture, api, unread, element } = await renderMonitoring([rule], [alert]);
    const alertCallsBefore = api.listAlerts.mock.calls.length;

    clickButton(element, 'Evaluate now');
    fixture.detectChanges();

    expect(api.evaluateRule).toHaveBeenCalledWith('rule-1');
    expect(element.textContent ?? '').toContain('new alert was created');
    expect(element.textContent ?? '').toContain('34.2 °C');
    expect(element.textContent ?? '').toContain('Contains synthetic data');
    expect(element.textContent ?? '').toContain('Open-Meteo Historical Weather API (ERA5)');
    expect(element.textContent ?? '').toContain('Weather data by Open-Meteo.com');
    expect(api.listAlerts.mock.calls.length).toBeGreaterThan(alertCallsBefore);
    expect(unread.refresh).toHaveBeenCalled();
  });

  it('keeps the synthetic label when provenance is partial', async () => {
    const partialProvenance = {
      provider: 'hybrid',
      dataset: 'Open-Meteo Historical Weather API (ERA5) + heatscope-synthetic-v1',
    };
    const { fixture, element } = await renderMonitoring(
      [rule],
      [{ ...alert, provenance: partialProvenance }],
      partialProvenance,
    );

    clickButton(element, 'Evaluate now');
    fixture.detectChanges();
    const evaluation = element.querySelector('.evaluation-result');
    expect(evaluation?.querySelector('.synthetic-label')?.textContent?.trim()).toBe(
      'Contains synthetic data',
    );
    expect(
      [...(evaluation?.querySelectorAll('.provenance dt') ?? [])].map((dt) =>
        dt.textContent?.trim(),
      ),
    ).toEqual(['Provider', 'Dataset']);

    clickButton(element, 'Alerts');
    fixture.detectChanges();
    const alertCard = element.querySelector('.alert-card');
    expect(alertCard?.querySelector('.synthetic-label')?.textContent?.trim()).toBe(
      'Contains synthetic data',
    );
    expect(
      [...(alertCard?.querySelectorAll('.provenance dt') ?? [])].map((dt) =>
        dt.textContent?.trim(),
      ),
    ).toEqual(['Provider', 'Dataset']);
  });

  it('pauses a rule from the list', async () => {
    const { fixture, api, element } = await renderMonitoring([rule], []);
    clickButton(element, 'Pause');
    fixture.detectChanges();
    expect(api.updateRule).toHaveBeenCalledWith('rule-1', { isActive: false });
    expect(element.textContent ?? '').toContain('Paused');
  });

  it('marks an alert read and updates the unread count', async () => {
    const { fixture, api, unread, element } = await renderMonitoring([rule], [alert]);
    clickButton(element, 'Alerts');
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain('Contains synthetic data');
    expect(element.textContent ?? '').toContain('observed vs 33.0 °C threshold');
    expect(element.textContent ?? '').toContain('Provider');
    expect(element.textContent ?? '').toContain('hybrid');
    expect(element.textContent ?? '').toContain('Attribution');

    clickButton(element, 'Mark read');
    fixture.detectChanges();

    expect(api.markAlertRead).toHaveBeenCalledWith('alert-1');
    expect(unread.set).toHaveBeenCalledWith(0);
    expect(element.textContent ?? '').toContain('Read');
  });

  it('deletes truthfully and refreshes alerts and the unread badge', async () => {
    const { fixture, api, unread, element } = await renderMonitoring([rule], [alert]);
    const alertCallsBefore = api.listAlerts.mock.calls.length;
    const refreshBefore = unread.refresh.mock.calls.length;

    clickButton(element, 'Delete');
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain(
      'Delete this rule and all of its alerts? This cannot be undone.',
    );
    clickButton(element, 'Delete');
    fixture.detectChanges();

    expect(api.deleteRule).toHaveBeenCalledWith('rule-1');
    expect(api.listAlerts.mock.calls.length).toBeGreaterThan(alertCallsBefore);
    expect(unread.refresh.mock.calls.length).toBeGreaterThan(refreshBefore);
  });

  it('disables evaluate on paused rules with a hint', async () => {
    const { element } = await renderMonitoring([{ ...rule, isActive: false }], []);
    const evaluate = [...element.querySelectorAll('button')].find((button) =>
      button.textContent?.includes('Evaluate now'),
    );
    expect(evaluate?.disabled).toBe(true);
    expect(element.textContent ?? '').toContain('Paused rules are not evaluated');
  });

  it('refreshes the list when toggling a ghost rule returns 404', async () => {
    const { fixture, api, element } = await renderMonitoring([rule], []);
    api.updateRule.mockReturnValue(throwError(() => new HttpErrorResponse({ status: 404 })));
    const listCallsBefore = api.listRules.mock.calls.length;

    clickButton(element, 'Pause');
    fixture.detectChanges();

    expect(api.listRules.mock.calls.length).toBeGreaterThan(listCallsBefore);
    expect(element.textContent ?? '').toContain('no longer exists');
  });

  it('syncs the tab to the URL and follows back/forward changes', async () => {
    const { fixture, navigate, route, queryParamMap, element } = await renderMonitoring(
      [rule],
      [alert],
    );
    clickButton(element, 'Alerts');
    fixture.detectChanges();
    expect(navigate).toHaveBeenCalledWith([], {
      relativeTo: route,
      queryParams: { tab: 'alerts' },
      queryParamsHandling: 'merge',
    });
    expect(element.querySelector('[role="tabpanel"]')?.id).toBe('monitoring-panel-alerts');

    queryParamMap.next(convertToParamMap({}));
    fixture.detectChanges();
    expect(element.querySelector('[role="tabpanel"]')?.id).toBe('monitoring-panel-rules');
  });

  it('resets and reloads when the signed-in user changes', async () => {
    const { fixture, api, unread, user, element } = await renderMonitoring([rule], [alert]);
    expect(element.textContent ?? '').toContain('Shomolu heat watch');
    api.listRules.mockReturnValue(of(page([])));
    api.listAlerts.mockReturnValue(of(page([])));
    const clearBefore = unread.clear.mock.calls.length;

    user.set({ id: 'user-2' });
    fixture.detectChanges();

    expect(unread.clear.mock.calls.length).toBeGreaterThan(clearBefore);
    expect(element.textContent ?? '').not.toContain('Shomolu heat watch');
    expect(element.textContent ?? '').toContain('No monitoring rules yet');
  });

  it('keeps mark-all enabled when the badge is a stale zero but unread alerts show', async () => {
    const { fixture, unread, element } = await renderMonitoring([rule], [alert]);
    unread.count.set(0);
    clickButton(element, 'Alerts');
    fixture.detectChanges();
    const markAll = [...element.querySelectorAll('button')].find((button) =>
      button.textContent?.includes('Mark all read'),
    );
    expect(markAll?.disabled).toBe(false);
  });

  it('shows empty states for rules and alerts', async () => {
    const { fixture, element } = await renderMonitoring([], []);
    expect(element.textContent ?? '').toContain('No monitoring rules yet');
    clickButton(element, 'Alerts');
    fixture.detectChanges();
    expect(element.textContent ?? '').toContain('No alerts yet');
  });
});
