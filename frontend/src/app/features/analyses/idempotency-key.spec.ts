import type { AnalysisCreate } from '../../api/generated/types.gen';
import { IdempotencyKeyTracker } from './idempotency-key';

const payload: AnalysisCreate = {
  areaId: 'area-1',
  name: 'Lagos heat check',
  startDate: '2026-12-16',
  endDate: '2026-12-22',
  resolutionMeters: 500,
  dataMode: 'hybrid',
};

function counterGenerator(): () => string {
  let count = 0;
  return () => `key-${++count}`;
}

describe('IdempotencyKeyTracker', () => {
  it('reuses the key when the identical payload is retried', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    expect(tracker.keyFor(payload)).toBe('key-1');
    expect(tracker.keyFor({ ...payload })).toBe('key-1');
  });

  it('regenerates the key when any payload field changes', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    expect(tracker.keyFor(payload)).toBe('key-1');
    expect(tracker.keyFor({ ...payload, name: 'Other name' })).toBe('key-2');
    expect(tracker.keyFor({ ...payload, name: 'Other name', resolutionMeters: 250 })).toBe('key-3');
    expect(
      tracker.keyFor({ ...payload, name: 'Other name', resolutionMeters: 250, dataMode: 'real' }),
    ).toBe('key-4');
  });

  it('regenerates the key after a success even for the same payload', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    expect(tracker.keyFor(payload)).toBe('key-1');
    tracker.markSucceeded();
    expect(tracker.keyFor(payload)).toBe('key-2');
  });
});
