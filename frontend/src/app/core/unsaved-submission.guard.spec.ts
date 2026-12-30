import { describe, expect, it } from 'vitest';

import { unsavedSubmissionGuard } from './unsaved-submission.guard';

describe('unsavedSubmissionGuard', () => {
  it('blocks leaving while a submission is in flight and allows it afterwards', () => {
    let submitting = true;
    const component = { canLeave: () => !submitting };
    const route = {} as never;
    const state = {} as never;
    const nextState = {} as never;

    expect(unsavedSubmissionGuard(component, route, state, nextState)).toBe(false);
    submitting = false;
    expect(unsavedSubmissionGuard(component, route, state, nextState)).toBe(true);
  });
});
