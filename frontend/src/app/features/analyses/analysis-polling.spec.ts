import { Observable, of, throwError } from 'rxjs';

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
