import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';

import type {
  AreaCreate,
  AreaResponse,
  AreaUpdate,
  EnvelopeAreaDeleteResponse,
  EnvelopeAreaResponse,
  EnvelopeListAreaResponse,
  ListAreasApiV1AreasGetData,
} from '../../api/generated/types.gen';
import { environment } from '../../../environments/environment';
import type { Page } from './page';

export type AreaListQuery = NonNullable<ListAreasApiV1AreasGetData['query']>;

@Injectable({ providedIn: 'root' })
export class AreasApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = `${environment.apiBaseUrl}/areas`;

  list(query: AreaListQuery): Observable<Page<AreaResponse>> {
    let params = new HttpParams();
    if (query.page !== undefined) params = params.set('page', query.page);
    if (query.limit !== undefined) params = params.set('limit', query.limit);
    if (query.sort !== undefined) params = params.set('sort', query.sort);
    return this.http.get<EnvelopeListAreaResponse>(this.baseUrl, { params }).pipe(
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

  get(areaId: string): Observable<AreaResponse> {
    return this.http
      .get<EnvelopeAreaResponse>(`${this.baseUrl}/${encodeURIComponent(areaId)}`)
      .pipe(map((response) => response.data));
  }

  create(payload: AreaCreate): Observable<AreaResponse> {
    return this.http
      .post<EnvelopeAreaResponse>(this.baseUrl, payload)
      .pipe(map((response) => response.data));
  }

  update(areaId: string, payload: AreaUpdate): Observable<AreaResponse> {
    return this.http
      .patch<EnvelopeAreaResponse>(`${this.baseUrl}/${encodeURIComponent(areaId)}`, payload)
      .pipe(map((response) => response.data));
  }

  delete(areaId: string): Observable<string> {
    return this.http
      .delete<EnvelopeAreaDeleteResponse>(`${this.baseUrl}/${encodeURIComponent(areaId)}`)
      .pipe(map((response) => response.data.message));
  }
}
