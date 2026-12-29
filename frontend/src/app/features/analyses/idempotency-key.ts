import type { AnalysisCreate } from '../../api/generated/types.gen';

/**
 * One key per intended submission. A retry of the identical payload after a
 * network or server failure reuses the key so the server can deduplicate it;
 * any payload change, or a success, starts a new intended submission.
 */
export class IdempotencyKeyTracker {
  private fingerprint: string | null = null;
  private key: string | null = null;

  constructor(private readonly generate: () => string = () => crypto.randomUUID()) {}

  keyFor(payload: AnalysisCreate): string {
    const fingerprint = fingerprintOf(payload);
    if (this.key === null || this.fingerprint !== fingerprint) {
      this.key = this.generate();
      this.fingerprint = fingerprint;
    }
    return this.key;
  }

  markSucceeded(): void {
    this.key = null;
    this.fingerprint = null;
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
