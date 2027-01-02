import { HttpClient, HttpParams, type HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';

import type {
  AnalysisCreate,
  AnalysisResponse,
  AnalysisResultsResponse,
  EnvelopeAnalysisResponse,
  EnvelopeAnalysisResultsResponse,
  EnvelopeListAnalysisResponse,
  ListAnalysesApiV1AnalysesGetData,
} from '../../api/generated/types.gen';
import { environment } from '../../../environments/environment';
import type { Page } from './page';

export type AnalysisListQuery = NonNullable<ListAnalysesApiV1AnalysesGetData['query']>;

@Injectable({ providedIn: 'root' })
export class AnalysesApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = `${environment.apiBaseUrl}/analyses`;

  list(query: AnalysisListQuery): Observable<Page<AnalysisResponse>> {
    let params = new HttpParams();
    if (query.page !== undefined) params = params.set('page', query.page);
    if (query.limit !== undefined) params = params.set('limit', query.limit);
    if (query.sort !== undefined) params = params.set('sort', query.sort);
    if (query.status) params = params.set('status', query.status);
    if (query.areaId) params = params.set('areaId', query.areaId);
    return this.http.get<EnvelopeListAnalysisResponse>(this.baseUrl, { params }).pipe(
      map((response) => ({
        items: response.data,
        pagination: response.meta.pagination ?? {
          page: query.page ?? 1,
          limit: query.limit ?? response.data.length,
          total: response.data.length,
          totalPages: response.data.length === 0 ? 0 : 1,
        },
      })),
    );
  }

  submit(payload: AnalysisCreate, idempotencyKey: string): Observable<AnalysisResponse> {
    return this.http
      .post<EnvelopeAnalysisResponse>(this.baseUrl, payload, {
        headers: { 'Idempotency-Key': idempotencyKey },
      })
      .pipe(map((response) => response.data));
  }

  get(analysisId: string): Observable<AnalysisResponse> {
    return this.http
      .get<EnvelopeAnalysisResponse>(`${this.baseUrl}/${encodeURIComponent(analysisId)}`)
      .pipe(map((response) => response.data));
  }

  results(analysisId: string): Observable<AnalysisResultsResponse> {
    return this.http
      .get<EnvelopeAnalysisResultsResponse>(
        `${this.baseUrl}/${encodeURIComponent(analysisId)}/results`,
      )
      .pipe(map((response) => response.data));
  }

  // The export endpoint needs the Authorization header the auth interceptor
  // adds, so it cannot be a plain anchor download: fetch the file as a blob
  // and let the caller save it. The full response is returned so the caller
  // can honour the server's Content-Disposition filename.
  exportAnalysis(analysisId: string, format: 'csv' | 'json'): Observable<HttpResponse<Blob>> {
    return this.http.get(`${this.baseUrl}/${encodeURIComponent(analysisId)}/export`, {
      params: new HttpParams().set('format', format),
      responseType: 'blob',
      observe: 'response',
    });
  }
}
