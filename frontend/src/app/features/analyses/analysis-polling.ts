import { Observable, SchedulerLike, Subscription, timer } from 'rxjs';

import type {
  AnalysisResponse,
  AnalysisStage,
  AnalysisStatus,
} from '../../api/generated/types.gen';
import { httpStatus } from '../../core/api-error';
import { stageLabel } from '../../shared/format';

export const POLL_INTERVAL_MS = 2000;
export const POLL_MAX_BACKOFF_MS = 30_000;

// Retrying these cannot succeed: the request itself is wrong, the session is
// gone, or the analysis is not there. Anything else (network, 429, 5xx) is
// treated as transient and retried with backoff.
const PERMANENT_HTTP_STATUSES: ReadonlySet<number> = new Set([400, 401, 403, 404]);

export function isTerminalStatus(status: AnalysisStatus): boolean {
  return status === 'succeeded' || status === 'failed';
}

export interface PollOptions {
  intervalMs?: number;
  maxBackoffMs?: number;
  scheduler?: SchedulerLike;
  onPollError?: (error: unknown) => void;
}

/**
 * Emits the analysis immediately, then polls until a terminal status, which
 * is emitted before completing. The next poll is scheduled only after the
 * previous response arrives, so a response slower than the interval still
 * emits instead of being cancelled by the next tick.
 *
 * A failure before the first successful load propagates so the page can show
 * an error, and so does a permanent failure (400/401/403/404) at any point,
 * because retrying it can never succeed. A later transient failure is
 * reported through onPollError and polling continues with bounded
 * exponential backoff (interval, doubling, capped at maxBackoffMs); a
 * success resets the backoff. Unsubscribing stops any in-flight request and
 * any scheduled poll.
 */
export function pollAnalysis(
  fetchAnalysis: () => Observable<AnalysisResponse>,
  options: PollOptions = {},
): Observable<AnalysisResponse> {
  const intervalMs = options.intervalMs ?? POLL_INTERVAL_MS;
  const maxBackoffMs = Math.max(intervalMs, options.maxBackoffMs ?? POLL_MAX_BACKOFF_MS);
  return new Observable<AnalysisResponse>((subscriber) => {
    let loadedOnce = false;
    let consecutiveFailures = 0;
    let stopped = false;
    let pending: Subscription | null = null;

    const schedule = (delayMs: number): void => {
      pending = timer(delayMs, options.scheduler).subscribe(() => attempt());
    };

    const attempt = (): void => {
      if (stopped) {
        return;
      }
      let emitted = false;
      pending = fetchAnalysis().subscribe({
        next: (analysis) => {
          emitted = true;
          loadedOnce = true;
          consecutiveFailures = 0;
          subscriber.next(analysis);
          if (stopped) {
            return;
          }
          if (isTerminalStatus(analysis.status)) {
            stopped = true;
            subscriber.complete();
          } else {
            schedule(intervalMs);
          }
        },
        error: (error: unknown) => {
          if (stopped) {
            return;
          }
          const status = httpStatus(error);
          if (!loadedOnce || (status !== null && PERMANENT_HTTP_STATUSES.has(status))) {
            stopped = true;
            subscriber.error(error);
            return;
          }
          consecutiveFailures += 1;
          options.onPollError?.(error);
          const backoffMs = Math.min(maxBackoffMs, intervalMs * 2 ** (consecutiveFailures - 1));
          schedule(backoffMs);
        },
        complete: () => {
          // An HTTP fetch emits before completing; if one ever completes
          // empty, keep polling rather than leaving the page hanging.
          if (!stopped && !emitted) {
            schedule(intervalMs);
          }
        },
      });
    };

    attempt();
    return () => {
      stopped = true;
      pending?.unsubscribe();
    };
  });
}

export type StageState = 'done' | 'current' | 'upcoming' | 'failed';

export interface StageStep {
  stage: AnalysisStage;
  label: string;
  state: StageState;
}

const PIPELINE_STAGES: readonly AnalysisStage[] = [
  'queued',
  'gridding',
  'fetching',
  'classifying',
  'persisting',
  'completed',
];

export function stageTimeline(analysis: AnalysisResponse): StageStep[] {
  if (analysis.status === 'failed' || analysis.stage === 'failed') {
    // The stage where it failed is not recorded, so earlier steps are not
    // claimed as done.
    return [
      ...PIPELINE_STAGES.slice(0, -1).map((stage) => ({
        stage,
        label: stageLabel(stage),
        state: 'upcoming' as const,
      })),
      { stage: 'failed' as const, label: 'Failed', state: 'failed' as const },
    ];
  }
  const currentIndex = PIPELINE_STAGES.indexOf(analysis.stage);
  return PIPELINE_STAGES.map((stage, index) => ({
    stage,
    label: stageLabel(stage),
    state:
      analysis.status === 'succeeded' || index < currentIndex
        ? ('done' as const)
        : index === currentIndex
          ? ('current' as const)
          : ('upcoming' as const),
  }));
}
