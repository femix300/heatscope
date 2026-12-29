import { EMPTY, Observable, SchedulerLike, catchError, switchMap, takeWhile, timer } from 'rxjs';

import type {
  AnalysisResponse,
  AnalysisStage,
  AnalysisStatus,
} from '../../api/generated/types.gen';
import { stageLabel } from '../../shared/format';

export const POLL_INTERVAL_MS = 2000;

export function isTerminalStatus(status: AnalysisStatus): boolean {
  return status === 'succeeded' || status === 'failed';
}

export interface PollOptions {
  intervalMs?: number;
  scheduler?: SchedulerLike;
  onPollError?: (error: unknown) => void;
}

/**
 * Emits the analysis immediately, then every interval until a terminal
 * status, which is emitted before completing. A failure before the first
 * successful load propagates so the page can show an error; a later failure
 * is reported through onPollError and polling continues, because one dropped
 * request does not mean the analysis itself failed. Unsubscribing stops all
 * further requests.
 */
export function pollAnalysis(
  fetchAnalysis: () => Observable<AnalysisResponse>,
  options: PollOptions = {},
): Observable<AnalysisResponse> {
  const intervalMs = options.intervalMs ?? POLL_INTERVAL_MS;
  let loadedOnce = false;
  return timer(0, intervalMs, options.scheduler).pipe(
    switchMap(() =>
      fetchAnalysis().pipe(
        catchError((error: unknown) => {
          if (!loadedOnce) {
            throw error;
          }
          options.onPollError?.(error);
          return EMPTY;
        }),
      ),
    ),
    takeWhile((analysis) => {
      loadedOnce = true;
      return !isTerminalStatus(analysis.status);
    }, true),
  );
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
