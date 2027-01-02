import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, map } from 'rxjs';

import { environment } from '../../../environments/environment';

// Local mirror of the Phase 7 backend contract. The generated OpenAPI types
// replace these once the backend schema is regenerated; do not edit the
// generated files by hand in the meantime.

export interface ApiKeySummary {
  id: string;
  name: string;
  prefix: string;
  expiresAt: string | null;
  lastUsedAt: string | null;
  revokedAt: string | null;
  createdAt: string;
  isActive: boolean;
}

export interface CreatedApiKey {
  id: string;
  name: string;
  prefix: string;
  // The full secret. The backend returns it only in the create response;
  // list responses carry the prefix alone, so this value cannot be
  // recovered once the reveal panel is dismissed.
  apiKey: string;
  expiresAt: string | null;
  createdAt: string;
}

export interface CreateApiKeyRequest {
  name: string;
  expiresInDays?: number;
}

interface Envelope<T> {
  success: true;
  data: T;
  meta: { requestId: string; timestamp: string };
}

@Injectable({ providedIn: 'root' })
export class ApiKeysApiService {
  private readonly http = inject(HttpClient);
  private readonly baseUrl = `${environment.apiBaseUrl}/api-keys`;

  list(): Observable<ApiKeySummary[]> {
    return this.http
      .get<Envelope<ApiKeySummary[]>>(this.baseUrl)
      .pipe(map((response) => response.data));
  }

  create(payload: CreateApiKeyRequest): Observable<CreatedApiKey> {
    return this.http
      .post<Envelope<CreatedApiKey>>(this.baseUrl, payload)
      .pipe(map((response) => response.data));
  }

  revoke(apiKeyId: string): Observable<string> {
    return this.http
      .delete<Envelope<{ message?: string }>>(`${this.baseUrl}/${encodeURIComponent(apiKeyId)}`)
      .pipe(map((response) => response.data.message ?? 'API key revoked.'));
  }
}
