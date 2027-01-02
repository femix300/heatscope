import { HttpErrorResponse } from '@angular/common/http';

import {
  exportErrorMessage,
  fallbackExportFilename,
  filenameFromContentDisposition,
  saveBlob,
} from './analysis-export';

describe('filenameFromContentDisposition', () => {
  it('reads a quoted filename', () => {
    expect(filenameFromContentDisposition('attachment; filename="heatscope-analysis-1.csv"')).toBe(
      'heatscope-analysis-1.csv',
    );
  });

  it('reads an unquoted filename', () => {
    expect(filenameFromContentDisposition('attachment; filename=export.json')).toBe('export.json');
  });

  it('prefers and decodes the RFC 5987 filename', () => {
    expect(
      filenameFromContentDisposition(
        'attachment; filename="fallback.csv"; filename*=UTF-8\'\'december%20heat.csv',
      ),
    ).toBe('december heat.csv');
  });

  it('strips any path separators from the server-provided name', () => {
    expect(filenameFromContentDisposition('attachment; filename="../../etc/passwd"')).toBe(
      'passwd',
    );
  });

  it('returns null when there is no usable filename', () => {
    expect(filenameFromContentDisposition(null)).toBeNull();
    expect(filenameFromContentDisposition('attachment')).toBeNull();
    expect(filenameFromContentDisposition('attachment; filename=""')).toBeNull();
  });
});

describe('fallbackExportFilename', () => {
  it('builds a name from the analysis id and format', () => {
    expect(fallbackExportFilename('analysis-1', 'csv')).toBe('heatscope-analysis-analysis-1.csv');
    expect(fallbackExportFilename('analysis-1', 'json')).toBe('heatscope-analysis-analysis-1.json');
  });
});

describe('saveBlob', () => {
  it('downloads through a temporary object URL and revokes it afterwards', () => {
    vi.useFakeTimers();
    const createObjectURL = vi.fn(() => 'blob:export-url');
    const revokeObjectURL = vi.fn();
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = revokeObjectURL;
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);
    const blob = new Blob(['a,b'], { type: 'text/csv' });

    saveBlob(blob, 'export.csv');

    expect(createObjectURL).toHaveBeenCalledWith(blob);
    expect(click).toHaveBeenCalledTimes(1);
    const anchor = click.mock.instances[0] as HTMLAnchorElement;
    expect(anchor.download).toBe('export.csv');
    expect(anchor.href).toContain('blob:export-url');
    expect(document.body.contains(anchor)).toBe(false);
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:export-url');
    click.mockRestore();
    vi.useRealTimers();
  });
});

describe('exportErrorMessage', () => {
  it('reads the server message out of a blob error body', async () => {
    const body = new Blob(
      [
        JSON.stringify({
          success: false,
          error: { code: 'NOT_FOUND', message: 'Analysis not found.' },
        }),
      ],
      { type: 'application/json' },
    );
    const error = new HttpErrorResponse({ status: 404, error: body });
    await expect(exportErrorMessage(error, 'Fallback.')).resolves.toBe('Analysis not found.');
  });

  it('falls back when the blob body is not a JSON envelope', async () => {
    const error = new HttpErrorResponse({
      status: 502,
      error: new Blob(['<html>Bad gateway</html>'], { type: 'text/html' }),
    });
    await expect(exportErrorMessage(error, 'Fallback.')).resolves.toBe('Fallback.');
  });

  it('uses the usual envelope parsing for non-blob errors', async () => {
    const error = new HttpErrorResponse({
      status: 409,
      error: { success: false, error: { code: 'CONFLICT', message: 'Not ready yet.' } },
    });
    await expect(exportErrorMessage(error, 'Fallback.')).resolves.toBe('Not ready yet.');
    await expect(exportErrorMessage(new Error('boom'), 'Fallback.')).resolves.toBe('Fallback.');
  });
});
