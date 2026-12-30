import type { AnalysisCreate } from '../../api/generated/types.gen';

// Enough to cover editing away and back a few times in one form session
// without retaining keys for every payload ever typed.
const MAX_RETAINED_KEYS = 16;

/**
 * One key per intended submission, retained per payload fingerprint. A retry
 * of an identical payload after a network or server failure reuses its key
 * so the server can deduplicate it, including after editing to a different
 * payload and back (A to B to A). A success clears only that payload's key,
 * so resubmitting it deliberately is a new intended submission while other
 * retained payloads keep their keys.
 */
export class IdempotencyKeyTracker {
  private readonly keys = new Map<string, string>();

  constructor(private readonly generate: () => string = () => crypto.randomUUID()) {}

  keyFor(payload: AnalysisCreate): string {
    const fingerprint = fingerprintOf(payload);
    const retained = this.keys.get(fingerprint);
    if (retained !== undefined) {
      // Refresh recency so the payload being retried is evicted last.
      this.keys.delete(fingerprint);
      this.keys.set(fingerprint, retained);
      return retained;
    }
    const key = this.generate();
    this.keys.set(fingerprint, key);
    while (this.keys.size > MAX_RETAINED_KEYS) {
      const oldest = this.keys.keys().next().value;
      if (oldest === undefined) {
        break;
      }
      this.keys.delete(oldest);
    }
    return key;
  }

  markSucceeded(payload: AnalysisCreate): void {
    this.keys.delete(fingerprintOf(payload));
  }
}

function fingerprintOf(payload: AnalysisCreate): string {
  return JSON.stringify([
    payload.areaId,
    payload.name,
    payload.startDate,
    payload.endDate,
    payload.resolutionMeters,
    payload.dataMode ?? null,
  ]);
}
