import { HttpErrorResponse } from '@angular/common/http';
import { Observable, Subject, delay, of, throwError } from 'rxjs';

import type { AnalysisResponse } from '../../api/generated/types.gen';
import { isTerminalStatus, pollAnalysis, stageTimeline } from './analysis-polling';

function analysis(overrides: Partial<AnalysisResponse> = {}): AnalysisResponse {
  return {
    id: 'analysis-1',
    areaId: 'area-1',
    name: 'Heat check',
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
    ...overrides,
  };
}

describe('pollAnalysis', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('polls every interval and stops after a terminal status', async () => {
    const responses = [
      analysis({ status: 'queued', stage: 'queued' }),
      analysis({ status: 'running', stage: 'fetching' }),
      analysis({ status: 'succeeded', stage: 'completed' }),
    ];
    let calls = 0;
    const seen: string[] = [];
    let completed = false;
    pollAnalysis(() => of(responses[Math.min(calls++, responses.length - 1)] as AnalysisResponse), {
      intervalMs: 2000,
    }).subscribe({
      next: (value) => seen.push(value.status),
      complete: () => {
        completed = true;
      },
    });

    await vi.advanceTimersByTimeAsync(0);
    expect(seen).toEqual(['queued']);
    await vi.advanceTimersByTimeAsync(2000);
    expect(seen).toEqual(['queued', 'running']);
    await vi.advanceTimersByTimeAsync(2000);
    expect(seen).toEqual(['queued', 'running', 'succeeded']);
    expect(completed).toBe(true);

    await vi.advanceTimersByTimeAsync(10000);
    expect(calls).toBe(3);
  });

  it('stops fetching when unsubscribed', async () => {
    let calls = 0;
    const subscription = pollAnalysis(
      () => {
        calls += 1;
        return of(analysis({ status: 'running', stage: 'gridding' }));
      },
      { intervalMs: 2000 },
    ).subscribe();

    await vi.advanceTimersByTimeAsync(0);
    expect(calls).toBe(1);
    subscription.unsubscribe();
    await vi.advanceTimersByTimeAsync(10000);
    expect(calls).toBe(1);
  });

  it('propagates a failure before the first successful load', async () => {
    const errors: unknown[] = [];
    pollAnalysis(() => throwError(() => new Error('down')), { intervalMs: 2000 }).subscribe({
      error: (error: unknown) => errors.push(error),
    });
    await vi.advanceTimersByTimeAsync(0);
    expect(errors).toHaveLength(1);
  });

  it('emits a response slower than the poll interval instead of cancelling it', async () => {
    let calls = 0;
    const seen: string[] = [];
    pollAnalysis(
      () => {
        calls += 1;
        const status = calls === 1 ? 'running' : 'succeeded';
        // Every response takes 5s against a 2s interval.
        return of(
          analysis({ status, stage: status === 'running' ? 'fetching' : 'completed' }),
        ).pipe(delay(5000));
      },
      { intervalMs: 2000 },
    ).subscribe((value) => seen.push(value.status));

    await vi.advanceTimersByTimeAsync(4999);
    expect(seen).toEqual([]);
    expect(calls).toBe(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(seen).toEqual(['running']);
    // The next poll is scheduled after the response, not on a fixed tick.
    await vi.advanceTimersByTimeAsync(1999);
    expect(calls).toBe(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls).toBe(2);
    await vi.advanceTimersByTimeAsync(5000);
    expect(seen).toEqual(['running', 'succeeded']);
  });

  it('backs off exponentially after repeated failures and caps the delay', async () => {
    let calls = 0;
    const pollErrors: unknown[] = [];
    pollAnalysis(
      () => {
        calls += 1;
        return calls === 1
          ? of(analysis({ status: 'running', stage: 'fetching' }))
          : throwError(() => new HttpErrorResponse({ status: 503 }));
      },
      { intervalMs: 2000, maxBackoffMs: 5000, onPollError: (error) => pollErrors.push(error) },
    ).subscribe();

    await vi.advanceTimersByTimeAsync(0);
    expect(calls).toBe(1);
    // Failure 1 at 2s, retry after 2s; failure 2, retry after 4s;
    // failure 3, retry after the 5s cap instead of 8s.
    await vi.advanceTimersByTimeAsync(2000);
    expect(calls).toBe(2);
    await vi.advanceTimersByTimeAsync(1999);
    expect(calls).toBe(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls).toBe(3);
    await vi.advanceTimersByTimeAsync(3999);
    expect(calls).toBe(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls).toBe(4);
    await vi.advanceTimersByTimeAsync(4999);
    expect(calls).toBe(4);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls).toBe(5);
    expect(pollErrors).toHaveLength(4);
  });

  it('resets the backoff after a successful poll', async () => {
    let calls = 0;
    const seen: string[] = [];
    pollAnalysis(
      () => {
        calls += 1;
        if (calls === 2 || calls === 3) {
          return throwError(() => new HttpErrorResponse({ status: 500 }));
        }
        return of(
          analysis(
            calls >= 4
              ? { status: 'succeeded', stage: 'completed' }
              : { status: 'running', stage: 'fetching' },
          ),
        );
      },
      { intervalMs: 2000 },
    ).subscribe((value) => seen.push(value.status));

    // t=0 success, t=2s fail, t=4s fail, t=8s success (4s backoff),
    // then terminal at the normal interval would be t=10s; here the
    // success at t=8s is already terminal, so nothing more is fetched.
    await vi.advanceTimersByTimeAsync(8000);
    expect(seen).toEqual(['running', 'succeeded']);
    await vi.advanceTimersByTimeAsync(10000);
    expect(calls).toBe(4);
  });

  it('stops and surfaces a permanent failure after a successful load', async () => {
    let calls = 0;
    const errors: unknown[] = [];
    const pollErrors: unknown[] = [];
    pollAnalysis(
      () => {
        calls += 1;
        return calls === 1
          ? of(analysis({ status: 'running', stage: 'fetching' }))
          : throwError(() => new HttpErrorResponse({ status: 404 }));
      },
      { intervalMs: 2000, onPollError: (error) => pollErrors.push(error) },
    ).subscribe({ error: (error: unknown) => errors.push(error) });

    await vi.advanceTimersByTimeAsync(2000);
    expect(errors).toHaveLength(1);
    expect(pollErrors).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(60000);
    expect(calls).toBe(2);
  });

  it('propagates a first-load failure immediately, permanent or not', async () => {
    for (const status of [404, 503]) {
      const errors: unknown[] = [];
      let calls = 0;
      pollAnalysis(
        () => {
          calls += 1;
          return throwError(() => new HttpErrorResponse({ status }));
        },
        { intervalMs: 2000 },
      ).subscribe({ error: (error: unknown) => errors.push(error) });
      await vi.advanceTimersByTimeAsync(10000);
      expect(errors).toHaveLength(1);
      expect(calls).toBe(1);
    }
  });

  it('unsubscribing cancels an in-flight request', async () => {
    const pending = new Subject<AnalysisResponse>();
    let tornDown = false;
    const subscription = pollAnalysis(
      () =>
        new Observable<AnalysisResponse>((subscriber) => {
          const inner = pending.subscribe(subscriber);
          return () => {
            tornDown = true;
            inner.unsubscribe();
          };
        }),
      { intervalMs: 2000 },
    ).subscribe();
    subscription.unsubscribe();
    expect(tornDown).toBe(true);
  });

  it('keeps polling after a transient failure once loaded', async () => {
    let calls = 0;
    const fetchAnalysis = (): Observable<AnalysisResponse> => {
      calls += 1;
      if (calls === 2) {
        return throwError(() => new Error('blip'));
      }
      return of(
        calls >= 3
          ? analysis({ status: 'failed', stage: 'failed' })
          : analysis({ status: 'running', stage: 'fetching' }),
      );
    };
    const seen: string[] = [];
    const pollErrors: unknown[] = [];
    pollAnalysis(fetchAnalysis, {
      intervalMs: 2000,
      onPollError: (error) => pollErrors.push(error),
    }).subscribe((value) => seen.push(value.status));

    await vi.advanceTimersByTimeAsync(4000);
    expect(seen).toEqual(['running', 'failed']);
    expect(pollErrors).toHaveLength(1);
    expect(calls).toBe(3);
  });
});

describe('isTerminalStatus', () => {
  it('treats only succeeded and failed as terminal', () => {
    expect(isTerminalStatus('succeeded')).toBe(true);
    expect(isTerminalStatus('failed')).toBe(true);
    expect(isTerminalStatus('queued')).toBe(false);
    expect(isTerminalStatus('running')).toBe(false);
  });
});

describe('stageTimeline', () => {
  it('marks earlier stages done and the current stage current', () => {
    const steps = stageTimeline(analysis({ status: 'running', stage: 'classifying' }));
    expect(steps.map((step) => step.state)).toEqual([
      'done',
      'done',
      'done',
      'current',
      'upcoming',
      'upcoming',
    ]);
  });

  it('marks every stage done on success', () => {
    const steps = stageTimeline(analysis({ status: 'succeeded', stage: 'completed' }));
    expect(steps.every((step) => step.state === 'done')).toBe(true);
  });

  it('ends in a failed step without claiming earlier stages done', () => {
    const steps = stageTimeline(analysis({ status: 'failed', stage: 'failed' }));
    expect(steps.at(-1)).toEqual({ stage: 'failed', label: 'Failed', state: 'failed' });
    expect(steps.slice(0, -1).every((step) => step.state === 'upcoming')).toBe(true);
  });
});
