import type { CanDeactivateFn } from '@angular/router';

export interface UnsavedSubmission {
  canLeave(): boolean;
}

export const unsavedSubmissionGuard: CanDeactivateFn<UnsavedSubmission> = (component) =>
  component.canLeave();
