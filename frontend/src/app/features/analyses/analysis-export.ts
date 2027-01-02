import { HttpErrorResponse } from '@angular/common/http';

import { apiErrorMessage } from '../../core/api-error';

export type AnalysisExportFormat = 'csv' | 'json';

export function fallbackExportFilename(analysisId: string, format: AnalysisExportFormat): string {
  return `heatscope-analysis-${analysisId}.${format}`;
}

/**
 * Reads the filename from a Content-Disposition header, handling both the
 * plain `filename="..."` form and the RFC 5987 `filename*=UTF-8''...` form.
 * Returns null when the header is absent or carries no usable filename, so
 * the caller can fall back to a locally built name. Any path separators in
 * the server-provided name are stripped: it is a download name, never a path.
 */
export function filenameFromContentDisposition(header: string | null): string | null {
  if (!header) {
    return null;
  }
  const encoded = /filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)/.exec(header);
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]*))/.exec(header);
  const raw = encoded?.[1] ?? plain?.[1] ?? plain?.[2];
  if (!raw) {
    return null;
  }
  let decoded = raw.trim();
  if (encoded) {
    try {
      decoded = decodeURIComponent(decoded);
    } catch {
      // A malformed percent-encoding still leaves a usable plain name.
    }
  }
  const name = decoded.split(/[\\/]/).pop()?.trim() ?? '';
  return name ? name : null;
}

/**
 * Saves a blob through a temporary object URL and anchor click. The URL is
 * revoked on the next tick rather than immediately: some browsers read the
 * blob asynchronously after the click and would save an empty file if the
 * URL were already gone.
 */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * Error bodies for blob requests arrive as Blobs, so the usual envelope
 * parsing in apiErrorMessage cannot see the server message. Read and parse
 * the blob when there is one; anything unparseable falls back to the
 * caller's message.
 */
export async function exportErrorMessage(error: unknown, fallback: string): Promise<string> {
  if (error instanceof HttpErrorResponse && error.error instanceof Blob) {
    try {
      const parsed: unknown = JSON.parse(await error.error.text());
      const message = envelopeMessage(parsed);
      if (message) {
        return message;
      }
    } catch {
      // Not JSON (for example a proxy error page): use the fallback below.
    }
    return fallback;
  }
  return apiErrorMessage(error, fallback);
}

function envelopeMessage(body: unknown): string | null {
  if (typeof body !== 'object' || body === null) {
    return null;
  }
  const record = body as Record<string, unknown>;
  const errorBody = record['error'];
  if (record['success'] !== false || typeof errorBody !== 'object' || errorBody === null) {
    return null;
  }
  const message = (errorBody as Record<string, unknown>)['message'];
  return typeof message === 'string' && message ? message : null;
}
