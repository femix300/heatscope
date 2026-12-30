import { HttpErrorResponse } from '@angular/common/http';

import type { ErrorEnvelope } from '../api/generated/types.gen';

export function errorEnvelope(error: unknown): ErrorEnvelope | null {
  if (!(error instanceof HttpErrorResponse)) {
    return null;
  }
  const body: unknown = error.error;
  if (!isRecord(body) || body['success'] !== false || !isRecord(body['error'])) {
    return null;
  }
  const errorBody = body['error'];
  if (typeof errorBody['code'] !== 'string' || typeof errorBody['message'] !== 'string') {
    return null;
  }
  return body as unknown as ErrorEnvelope;
}

export function apiErrorMessage(error: unknown, fallback: string): string {
  return errorEnvelope(error)?.error.message ?? fallback;
}

export function apiFieldErrors(error: unknown): ReadonlyMap<string, string> {
  const details = errorEnvelope(error)?.error.details ?? [];
  return new Map(details.map((detail) => [detail.field, detail.issue]));
}

export function apiErrorCode(error: unknown): string | null {
  return errorEnvelope(error)?.error.code ?? null;
}

export function httpStatus(error: unknown): number | null {
  return error instanceof HttpErrorResponse ? error.status : null;
}

// Only 401/403 prove the refresh cookie is dead. Network failures, 429,
// and 5xx say nothing about the session and must not log the user out.
export function isDefinitiveAuthFailure(error: unknown): boolean {
  const status = httpStatus(error);
  return status === 401 || status === 403;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
