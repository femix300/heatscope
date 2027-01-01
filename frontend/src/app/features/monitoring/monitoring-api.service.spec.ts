import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';

import { MonitoringApiService, UnreadAlertsState } from './monitoring-api.service';

function setup() {
  TestBed.resetTestingModule();
  const requests: Subject<number>[] = [];
  const api = {
    unreadCount: vi.fn(() => {
      const request = new Subject<number>();
      requests.push(request);
      return request.asObservable();
    }),
  };
  TestBed.configureTestingModule({
    providers: [{ provide: MonitoringApiService, useValue: api }, UnreadAlertsState],
  });
  return { state: TestBed.inject(UnreadAlertsState), requests };
}

describe('UnreadAlertsState sequencing', () => {
  it('ignores a stale refresh that resolves after a newer one', () => {
    const { state, requests } = setup();
    state.refresh();
    state.refresh();
    requests[1]?.next(5);
    expect(state.count()).toBe(5);
    requests[0]?.next(9);
    expect(state.count()).toBe(5);
  });

  it('clear invalidates an in-flight refresh so the old user count cannot return', () => {
    const { state, requests } = setup();
    state.refresh();
    requests[0]?.next(3);
    expect(state.count()).toBe(3);

    state.refresh();
    state.clear();
    expect(state.count()).toBeNull();
    requests[1]?.next(3);
    expect(state.count()).toBeNull();

    state.refresh();
    requests[2]?.next(1);
    expect(state.count()).toBe(1);
  });

  it('a local set wins over a refresh started before it', () => {
    const { state, requests } = setup();
    state.refresh();
    state.set(0);
    requests[0]?.next(4);
    expect(state.count()).toBe(0);
  });
});

describe('MonitoringApiService action bodies', () => {
  it('sends no body for evaluate, mark-read, and mark-all-read', () => {
    TestBed.resetTestingModule();
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), MonitoringApiService],
    });
    const service = TestBed.inject(MonitoringApiService);
    const httpMock = TestBed.inject(HttpTestingController);

    service.evaluateRule('rule-1').subscribe();
    const evaluate = httpMock.expectOne((req) =>
      req.url.endsWith('/monitoring-rules/rule-1/evaluate'),
    );
    expect(evaluate.request.body).toBeNull();
    evaluate.flush({ success: true, data: { rule: {}, evaluation: {} }, meta: {} });

    service.markAlertRead('alert-1').subscribe();
    const markRead = httpMock.expectOne((req) => req.url.endsWith('/alerts/alert-1/read'));
    expect(markRead.request.body).toBeNull();
    markRead.flush({ success: true, data: {}, meta: {} });

    service.markAllAlertsRead().subscribe();
    const markAll = httpMock.expectOne((req) => req.url.endsWith('/alerts/mark-all-read'));
    expect(markAll.request.body).toBeNull();
    markAll.flush({ success: true, data: { updatedCount: 0 }, meta: {} });

    httpMock.verify();
  });
});
