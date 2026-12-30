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

  it('retains the key when editing away and back (A to B to A)', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    const edited = { ...payload, name: 'Other name' };
    expect(tracker.keyFor(payload)).toBe('key-1');
    expect(tracker.keyFor(edited)).toBe('key-2');
    expect(tracker.keyFor(payload)).toBe('key-1');
    expect(tracker.keyFor(edited)).toBe('key-2');
  });

  it('regenerates the key after a success even for the same payload', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    expect(tracker.keyFor(payload)).toBe('key-1');
    tracker.markSucceeded(payload);
    expect(tracker.keyFor(payload)).toBe('key-2');
  });

  it('clears only the succeeded payload, keeping other retained keys', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    const edited = { ...payload, name: 'Other name' };
    expect(tracker.keyFor(payload)).toBe('key-1');
    expect(tracker.keyFor(edited)).toBe('key-2');
    tracker.markSucceeded(payload);
    expect(tracker.keyFor(edited)).toBe('key-2');
    expect(tracker.keyFor(payload)).toBe('key-3');
  });

  it('bounds retained keys, evicting the least recently used payload', () => {
    const tracker = new IdempotencyKeyTracker(counterGenerator());
    const first = tracker.keyFor(payload);
    for (let index = 0; index < 20; index += 1) {
      tracker.keyFor({ ...payload, name: `Payload ${index}` });
    }
    expect(tracker.keyFor(payload)).not.toBe(first);
  });
});
