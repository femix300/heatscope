import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';
import { Observable, map } from 'rxjs';

import { environment } from '../../../environments/environment';
import type { PaginationMetaModel } from '../../api/generated/types.gen';
import type { Page } from '../../core/api/page';
import type {
  AlertListQuery,
  MonitoringAlert,
  MonitoringEvaluateResult,
  MonitoringRule,
  MonitoringRuleUpdate,
  MonitoringRuleWrite,
  RuleListQuery,
} from './monitoring.models';

interface Envelope<T> {
  success: true;
  data: T;
  meta: { requestId: string; timestamp: string; pagination?: PaginationMetaModel };
}

function toPage<T>(response: Envelope<T[]>, query: { page?: number; limit?: number }): Page<T> {
  return {
    items: response.data,
    pagination: response.meta.pagination ?? {
      page: query.page ?? 1,
      limit: query.limit ?? response.data.length,
      total: response.data.length,
      totalPages: response.data.length === 0 ? 0 : 1,
    },
  };
}

@Injectable({ providedIn: 'root' })
export class MonitoringApiService {
  private readonly http = inject(HttpClient);
  private readonly rulesUrl = `${environment.apiBaseUrl}/monitoring-rules`;
  private readonly alertsUrl = `${environment.apiBaseUrl}/alerts`;

  listRules(query: RuleListQuery): Observable<Page<MonitoringRule>> {
    let params = new HttpParams();
    if (query.page !== undefined) params = params.set('page', query.page);
    if (query.limit !== undefined) params = params.set('limit', query.limit);
    if (query.sort !== undefined) params = params.set('sort', query.sort);
    return this.http
      .get<Envelope<MonitoringRule[]>>(this.rulesUrl, { params })
      .pipe(map((response) => toPage(response, query)));
  }

  getRule(ruleId: string): Observable<MonitoringRule> {
    return this.http
      .get<Envelope<MonitoringRule>>(`${this.rulesUrl}/${encodeURIComponent(ruleId)}`)
      .pipe(map((response) => response.data));
  }

  createRule(payload: MonitoringRuleWrite): Observable<MonitoringRule> {
    return this.http
      .post<Envelope<MonitoringRule>>(this.rulesUrl, payload)
      .pipe(map((response) => response.data));
  }

  updateRule(ruleId: string, payload: MonitoringRuleUpdate): Observable<MonitoringRule> {
    return this.http
      .patch<Envelope<MonitoringRule>>(`${this.rulesUrl}/${encodeURIComponent(ruleId)}`, payload)
      .pipe(map((response) => response.data));
  }

  deleteRule(ruleId: string): Observable<string> {
    return this.http
      .delete<Envelope<{ message?: string }>>(`${this.rulesUrl}/${encodeURIComponent(ruleId)}`)
      .pipe(map((response) => response.data.message ?? 'Monitoring rule deleted successfully.'));
  }

  evaluateRule(ruleId: string): Observable<MonitoringEvaluateResult> {
    return this.http
      .post<Envelope<MonitoringEvaluateResult>>(
        `${this.rulesUrl}/${encodeURIComponent(ruleId)}/evaluate`,
        null,
      )
      .pipe(map((response) => response.data));
  }

  listAlerts(query: AlertListQuery): Observable<Page<MonitoringAlert>> {
    let params = new HttpParams();
    if (query.read !== undefined) params = params.set('read', query.read);
    if (query.ruleId) params = params.set('ruleId', query.ruleId);
    if (query.page !== undefined) params = params.set('page', query.page);
    if (query.limit !== undefined) params = params.set('limit', query.limit);
    if (query.sort !== undefined) params = params.set('sort', query.sort);
    return this.http
      .get<Envelope<MonitoringAlert[]>>(this.alertsUrl, { params })
      .pipe(map((response) => toPage(response, query)));
  }

  unreadCount(): Observable<number> {
    return this.http
      .get<Envelope<number | { unreadCount?: number; count?: number }>>(
        `${this.alertsUrl}/unread-count`,
      )
      .pipe(
        map((response) =>
          typeof response.data === 'number'
            ? response.data
            : (response.data.unreadCount ?? response.data.count ?? 0),
        ),
      );
  }

  markAlertRead(alertId: string): Observable<MonitoringAlert> {
    return this.http
      .patch<Envelope<MonitoringAlert>>(
        `${this.alertsUrl}/${encodeURIComponent(alertId)}/read`,
        null,
      )
      .pipe(map((response) => response.data));
  }

  markAllAlertsRead(): Observable<{ updatedCount: number }> {
    return this.http
      .post<Envelope<{ updatedCount?: number; markedRead?: number; count?: number }>>(
        `${this.alertsUrl}/mark-all-read`,
        null,
      )
      .pipe(
        map((response) => ({
          updatedCount:
            response.data.updatedCount ?? response.data.markedRead ?? response.data.count ?? 0,
        })),
      );
  }
}

/**
 * Shared unread-alert count for the nav badge and dashboard. A failed fetch
 * leaves the last known count in place instead of breaking the shell: the
 * badge is a hint, not a source of truth.
 *
 * Every refresh, local set, and clear bumps a generation token, and only
 * the newest generation may write. A slow response for the previous user
 * (or from before a mark-read) therefore cannot overwrite the count that
 * replaced it, and clear() invalidates anything still in flight.
 */
@Injectable({ providedIn: 'root' })
export class UnreadAlertsState {
  private readonly api = inject(MonitoringApiService);
  private generation = 0;

  readonly count = signal<number | null>(null);

  refresh(): void {
    const generation = ++this.generation;
    this.api.unreadCount().subscribe({
      next: (count) => {
        if (generation === this.generation) {
          this.count.set(count);
        }
      },
      error: () => undefined,
    });
  }

  set(count: number): void {
    this.generation += 1;
    this.count.set(Math.max(0, count));
  }

  clear(): void {
    this.generation += 1;
    this.count.set(null);
  }
}
