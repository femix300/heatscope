import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { catchError, forkJoin, of } from 'rxjs';

import type { AnalysisResponse, AreaResponse } from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import { AuthService } from '../../core/auth.service';
import { MonitoringApiService, UnreadAlertsState } from '../monitoring/monitoring-api.service';
import {
  AnalysisStatusComponent,
  DataModeLabelComponent,
} from '../../shared/analysis-status.component';
import { formatDateTime, formatNumber } from '../../shared/format';

interface DashboardData {
  areasTotal: number;
  analysesTotal: number;
  succeeded: number;
  inProgress: number;
  failed: number;
  monitoringRules: number | null;
  unreadAlerts: number | null;
  recentAreas: AreaResponse[];
  recentAnalyses: AnalysisResponse[];
}

@Component({
  selector: 'app-dashboard',
  imports: [RouterLink, AnalysisStatusComponent, DataModeLabelComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>Dashboard</h1>
          <p>
            @if (user(); as currentUser) {
              Signed in as {{ currentUser.displayName ?? currentUser.email }}.
            }
            Areas you have drawn and the heat analyses run over them. Synthetic and hybrid results
            are labelled wherever they appear.
          </p>
        </div>
        <div class="actions">
          <a class="button button-secondary" routerLink="/areas/new">Create area</a>
          <a class="button" routerLink="/analyses/new">New analysis</a>
        </div>
      </header>

      @if (loading()) {
        <section class="card loading-state" aria-live="polite">
          <h2>Loading your dashboard</h2>
          <p class="muted">Fetching areas and analyses.</p>
        </section>
      } @else if (error(); as message) {
        <section class="card empty-state">
          <h2>Could not load the dashboard</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <button type="button" class="button" (click)="load()">Try again</button>
        </section>
      } @else if (data(); as dashboard) {
        <section class="counts" aria-label="Overview counts">
          <article class="card count">
            <span class="count-value">{{ dashboard.areasTotal }}</span>
            <span class="count-label">Areas</span>
          </article>
          <article class="card count">
            <span class="count-value">{{ dashboard.analysesTotal }}</span>
            <span class="count-label">Analyses</span>
          </article>
          <article class="card count">
            <span class="count-value">{{ dashboard.succeeded }}</span>
            <span class="count-label">Succeeded</span>
          </article>
          <article class="card count">
            <span class="count-value">{{ dashboard.inProgress }}</span>
            <span class="count-label">Queued or running</span>
          </article>
          <article class="card count">
            <span class="count-value">{{ dashboard.failed }}</span>
            <span class="count-label">Failed</span>
          </article>
          <a class="card count count-link" routerLink="/monitoring">
            <span class="count-value">{{ dashboard.monitoringRules ?? '—' }}</span>
            <span class="count-label">Monitoring rules</span>
          </a>
          <a
            class="card count count-link"
            routerLink="/monitoring"
            [queryParams]="{ tab: 'alerts' }"
          >
            <span class="count-value">{{ dashboard.unreadAlerts ?? '—' }}</span>
            <span class="count-label">Unread alerts</span>
          </a>
        </section>

        <div class="columns">
          <section class="card panel" aria-labelledby="recent-areas-heading">
            <div class="panel-header">
              <h2 id="recent-areas-heading">Recent areas</h2>
              <a routerLink="/areas">All areas</a>
            </div>
            @if (dashboard.recentAreas.length === 0) {
              <div class="empty-state">
                <p>No areas yet. Draw a polygon to define where an analysis runs.</p>
                <a class="button" routerLink="/areas/new">Create area</a>
              </div>
            } @else {
              <ul class="rows">
                @for (area of dashboard.recentAreas; track area.id) {
                  <li>
                    <div>
                      <a [routerLink]="['/areas', area.id, 'edit']">{{ area.name }}</a>
                      <span class="muted row-meta">
                        {{ formatNumber(area.areaKm2, 2) }} km² · created
                        {{ formatDateTime(area.createdAt) }} UTC
                      </span>
                    </div>
                    <a
                      class="button button-secondary"
                      routerLink="/analyses/new"
                      [queryParams]="{ areaId: area.id }"
                    >
                      Analyse
                    </a>
                  </li>
                }
              </ul>
            }
          </section>

          <section class="card panel" aria-labelledby="recent-analyses-heading">
            <div class="panel-header">
              <h2 id="recent-analyses-heading">Recent analyses</h2>
              <a routerLink="/analyses">All analyses</a>
            </div>
            @if (dashboard.recentAnalyses.length === 0) {
              <div class="empty-state">
                <p>No analyses yet. Submit one over an area to see its heat bands.</p>
                <a class="button" routerLink="/analyses/new">New analysis</a>
              </div>
            } @else {
              <ul class="rows">
                @for (analysis of dashboard.recentAnalyses; track analysis.id) {
                  <li>
                    <div>
                      <a [routerLink]="['/analyses', analysis.id]">{{ analysis.name }}</a>
                      <span class="muted row-meta">
                        {{ analysis.startDate }} to {{ analysis.endDate }} · created
                        {{ formatDateTime(analysis.createdAt) }} UTC
                      </span>
                      <span class="row-labels">
                        <app-analysis-status [status]="analysis.status" />
                        <app-data-mode-label [mode]="analysis.dataMode" />
                      </span>
                    </div>
                  </li>
                }
              </ul>
            }
          </section>
        </div>
      }
    </main>
  `,
  styles: `
    .actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
    }
    .counts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(9.5rem, 1fr));
      gap: 1rem;
      margin-bottom: 1rem;
    }
    .count {
      display: grid;
      gap: 0.2rem;
      padding: 1.1rem 1.2rem;
    }
    .count-value {
      font-size: 1.9rem;
      font-weight: 750;
      letter-spacing: -0.03em;
    }
    .count-label {
      color: var(--muted);
      font-size: 0.88rem;
      font-weight: 650;
    }
    .count-link {
      color: inherit;
      text-decoration: none;
    }
    .count-link:hover {
      border-color: var(--teal);
    }
    .columns {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(22rem, 100%), 1fr));
      gap: 1rem;
      align-items: start;
    }
    .panel {
      padding: 1.2rem;
    }
    .panel-header {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 1rem;
    }
    .panel-header h2 {
      margin: 0 0 0.8rem;
      font-size: 1.15rem;
    }
    .rows {
      display: grid;
      gap: 0;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .rows li {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 0.8rem 0;
      border-bottom: 1px solid var(--border);
    }
    .rows li:last-child {
      border-bottom: 0;
      padding-bottom: 0;
    }
    .row-meta {
      display: block;
      margin-top: 0.2rem;
      font-size: 0.88rem;
    }
    .row-labels {
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
      margin-top: 0.45rem;
    }
    @media (max-width: 720px) {
      .actions .button {
        flex: 1;
      }
    }
  `,
})
export class DashboardComponent implements OnInit {
  private readonly areasApi = inject(AreasApiService);
  private readonly analysesApi = inject(AnalysesApiService);
  private readonly monitoringApi = inject(MonitoringApiService);
  private readonly unreadState = inject(UnreadAlertsState);
  private readonly auth = inject(AuthService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly user = this.auth.user;
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly data = signal<DashboardData | null>(null);
  protected readonly formatDateTime = formatDateTime;
  protected readonly formatNumber = formatNumber;
  private loadGeneration = 0;

  constructor() {
    // A different user signing in (for example in another tab) must not
    // keep seeing the previous user's counts and recent items.
    let lastUserId: string | null | undefined;
    effect(() => {
      const userId = this.user()?.id ?? null;
      if (lastUserId === undefined) {
        lastUserId = userId;
        return;
      }
      if (userId === lastUserId) {
        return;
      }
      lastUserId = userId;
      this.data.set(null);
      this.error.set(null);
      if (userId !== null) {
        this.load();
      } else {
        this.loadGeneration += 1;
        this.loading.set(false);
      }
    });
  }

  ngOnInit(): void {
    this.load();
  }

  protected load(): void {
    const generation = ++this.loadGeneration;
    const userId = this.user()?.id ?? null;
    this.loading.set(true);
    this.error.set(null);
    // Totals come from list pagination metadata; limit 1 keeps count calls cheap.
    forkJoin({
      areas: this.areasApi.list({ page: 1, limit: 5, sort: '-createdAt' }),
      analyses: this.analysesApi.list({ page: 1, limit: 5, sort: '-createdAt' }),
      succeeded: this.analysesApi.list({ page: 1, limit: 1, status: 'succeeded' }),
      queued: this.analysesApi.list({ page: 1, limit: 1, status: 'queued' }),
      running: this.analysesApi.list({ page: 1, limit: 1, status: 'running' }),
      failed: this.analysesApi.list({ page: 1, limit: 1, status: 'failed' }),
      // Monitoring counts degrade to an em dash rather than failing the
      // whole dashboard if that part of the API is unavailable.
      monitoringRules: this.monitoringApi
        .listRules({ page: 1, limit: 1 })
        .pipe(catchError(() => of(null))),
      unreadAlerts: this.monitoringApi.unreadCount().pipe(catchError(() => of(null))),
    })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          if (generation !== this.loadGeneration || userId !== (this.user()?.id ?? null)) {
            return;
          }
          this.data.set({
            areasTotal: result.areas.pagination.total,
            analysesTotal: result.analyses.pagination.total,
            succeeded: result.succeeded.pagination.total,
            inProgress: result.queued.pagination.total + result.running.pagination.total,
            failed: result.failed.pagination.total,
            monitoringRules: result.monitoringRules?.pagination.total ?? null,
            unreadAlerts: result.unreadAlerts,
            recentAreas: result.areas.items,
            recentAnalyses: result.analyses.items,
          });
          if (result.unreadAlerts !== null) {
            this.unreadState.set(result.unreadAlerts);
          }
          this.loading.set(false);
        },
        error: (error: unknown) => {
          if (generation !== this.loadGeneration || userId !== (this.user()?.id ?? null)) {
            return;
          }
          this.error.set(apiErrorMessage(error, 'Could not load the dashboard. Try again.'));
          this.loading.set(false);
        },
      });
  }
}
