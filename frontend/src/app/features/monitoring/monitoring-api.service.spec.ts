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
