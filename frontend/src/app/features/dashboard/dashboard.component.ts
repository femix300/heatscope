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

import type {
  AnalysisResponse,
  AnalysisResultsResponse,
  AreaResponse,
} from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import { AuthService } from '../../core/auth.service';
import { AnalysisHeatmapComponent } from '../analyses/heatmap.component';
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

interface HeroAnalysis {
  analysis: AnalysisResponse;
  results: AnalysisResultsResponse;
}

@Component({
  selector: 'app-dashboard',
  imports: [RouterLink, AnalysisStatusComponent, DataModeLabelComponent, AnalysisHeatmapComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <p class="eyebrow">Overview</p>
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
        <section aria-live="polite" aria-label="Loading your dashboard">
          <h2 class="sr-only">Loading your dashboard</h2>
          <div class="skeleton skeleton-hero"></div>
          <div class="skeleton skeleton-strip"></div>
          <div class="columns">
            <div class="skeleton skeleton-panel"></div>
            <div class="skeleton skeleton-panel"></div>
          </div>
          <p class="muted">Fetching areas and analyses.</p>
        </section>
      } @else if (error(); as message) {
        <section class="card empty-state">
          <h2>Could not load the dashboard</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <button type="button" class="button" (click)="load()">Try again</button>
        </section>
      } @else if (data(); as dashboard) {
        @if (heroLoading()) {
          <div class="skeleton skeleton-hero" aria-label="Loading latest analysis"></div>
        } @else if (hero(); as hero) {
          <section class="card hero rise" aria-labelledby="hero-heading">
            <div class="hero-map">
              <app-analysis-heatmap
                [heatmap]="hero.results.heatmap"
                [dataMode]="hero.results.dataMode"
                [containsSynthetic]="hero.results.provenance.containsSynthetic"
                [heatThresholds]="hero.results.statistics.heatThresholds ?? null"
              />
            </div>
            <div class="hero-stats">
              <p class="eyebrow">Latest analysis</p>
              <h2 id="hero-heading">
                <a [routerLink]="['/analyses', hero.analysis.id]">{{ hero.analysis.name }}</a>
              </h2>
              <p class="hero-dates mono">
                {{ hero.analysis.startDate }} to {{ hero.analysis.endDate }} ·
                {{ hero.analysis.resolutionMeters }} m grid
              </p>
              <p class="hero-mean">
                <span class="sr-only">
                  Area-weighted mean temperature
                  {{ formatNumber(hero.results.statistics.meanCelsius) }} degrees Celsius
                </span>
                <span aria-hidden="true">
                  {{ formatNumber(displayedMean()) }}<span class="hero-unit">°C</span>
                </span>
              </p>
              <p class="hero-mean-label">Area-weighted mean temperature</p>
              <dl class="hero-facts mono">
                <div>
                  <dt>Min</dt>
                  <dd>{{ formatNumber(hero.results.statistics.minCelsius) }} °C</dd>
                </div>
                <div>
                  <dt>Max</dt>
                  <dd>{{ formatNumber(hero.results.statistics.maxCelsius) }} °C</dd>
                </div>
                <div>
                  <dt>Cells</dt>
                  <dd>{{ hero.results.statistics.cellCount }}</dd>
                </div>
              </dl>
              <p class="row-labels">
                <app-analysis-status [status]="hero.analysis.status" />
                <app-data-mode-label [mode]="hero.analysis.dataMode" />
              </p>
              <div class="method-strip">
                <span class="method-label">Method</span>
                <span>
                  {{ hero.results.provenance.provider }} · {{ hero.results.provenance.dataset }} ·
                  retrieved {{ formatDateTime(hero.results.provenance.retrievedAt) }} UTC
                </span>
                <a [routerLink]="['/analyses', hero.analysis.id]">View full provenance</a>
              </div>
            </div>
          </section>
        } @else {
          <section class="card hero-empty rise" aria-labelledby="hero-empty-heading">
            <p class="eyebrow">Latest analysis</p>
            <h2 id="hero-empty-heading">No completed analysis yet</h2>
            <p class="muted">
              Run an analysis over an area and its heat map and mean temperature will lead this
              page.
            </p>
            <a class="button" routerLink="/analyses/new">New analysis</a>
          </section>
        }

        <section class="counts" aria-label="Overview counts">
          <article class="count">
            <span class="count-value mono">{{ dashboard.areasTotal }}</span>
            <span class="count-label">Areas</span>
          </article>
          <article class="count">
            <span class="count-value mono">{{ dashboard.analysesTotal }}</span>
            <span class="count-label">Analyses</span>
          </article>
          <article class="count">
            <span class="count-value mono">{{ dashboard.succeeded }}</span>
            <span class="count-label">Succeeded</span>
          </article>
          <article class="count">
            <span class="count-value mono">{{ dashboard.inProgress }}</span>
            <span class="count-label">Queued or running</span>
          </article>
          <article class="count">
            <span class="count-value mono">{{ dashboard.failed }}</span>
            <span class="count-label">Failed</span>
          </article>
          <a class="count count-link" routerLink="/monitoring">
            <span class="count-value mono">{{ dashboard.monitoringRules ?? '—' }}</span>
            <span class="count-label">Monitoring rules</span>
          </a>
          <a class="count count-link" routerLink="/monitoring" [queryParams]="{ tab: 'alerts' }">
            <span class="count-value mono">{{ dashboard.unreadAlerts ?? '—' }}</span>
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
                      <a class="row-name" [routerLink]="['/areas', area.id, 'edit']">
                        {{ area.name }}
                      </a>
                      <span class="muted row-meta mono">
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
                      <a class="row-name" [routerLink]="['/analyses', analysis.id]">
                        {{ analysis.name }}
                      </a>
                      <span class="muted row-meta mono">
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
    .skeleton-hero {
      min-height: 26rem;
      margin-bottom: 1.25rem;
    }
    .skeleton-strip {
      min-height: 5rem;
      margin-bottom: 1.25rem;
    }
    .skeleton-panel {
      min-height: 14rem;
    }
    .hero {
      display: grid;
      grid-template-columns: minmax(0, 1.55fr) minmax(260px, 1fr);
      gap: clamp(1.25rem, 3vw, 2.25rem);
      padding: clamp(1.1rem, 3vw, 1.75rem);
      margin-bottom: 1.25rem;
    }
    .hero-map {
      min-width: 0;
    }
    .hero-stats {
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      min-width: 0;
    }
    .hero-stats h2 {
      margin: 0 0 0.35rem;
      font-size: clamp(1.5rem, 3vw, 2rem);
      line-height: 1.1;
    }
    .hero-stats h2 a {
      color: var(--ink);
      text-decoration: none;
      transition: color var(--motion);
    }
    .hero-stats h2 a:hover {
      color: var(--accent);
    }
    .hero-dates {
      margin: 0;
      color: var(--faint);
      font-size: 0.8rem;
    }
    .hero-mean {
      margin: 1.4rem 0 0;
      font-family: var(--font-display);
      font-size: clamp(4.5rem, 9vw, 6.5rem);
      font-weight: 750;
      line-height: 0.95;
      letter-spacing: -0.04em;
    }
    .hero-unit {
      color: var(--accent);
      font-size: 0.42em;
      letter-spacing: 0;
      vertical-align: 0.9em;
    }
    .hero-mean-label {
      margin: 0.4rem 0 0;
      color: var(--muted);
      font-size: 0.9rem;
    }
    .hero-facts {
      display: flex;
      gap: 1.75rem;
      margin: 1.4rem 0 0;
      padding: 1rem 0 0;
      border-top: 1px solid var(--border);
      width: 100%;
    }
    .hero-facts dt {
      color: var(--faint);
      font-size: 0.68rem;
      letter-spacing: 0.1em;
      text-transform: uppercase;
    }
    .hero-facts dd {
      margin: 0.25rem 0 0;
      font-size: 1rem;
      font-weight: 600;
    }
    .method-strip {
      display: grid;
      gap: 0.45rem;
      width: 100%;
      margin-top: auto;
      padding: 0.95rem 1rem;
      border: 1px solid rgb(232 255 71 / 22%);
      border-radius: var(--radius-sm);
      background: rgb(232 255 71 / 5%);
      color: var(--muted);
      font-size: 0.88rem;
      line-height: 1.5;
    }
    .method-label {
      color: var(--accent);
      font-family: var(--font-mono);
      font-size: 0.68rem;
      font-weight: 600;
      letter-spacing: 0.14em;
      text-transform: uppercase;
    }
    .method-strip a {
      font-weight: 600;
    }
    .hero-empty {
      padding: clamp(1.6rem, 4vw, 2.5rem);
      margin-bottom: 1.25rem;
    }
    .hero-empty h2 {
      margin: 0 0 0.5rem;
      font-size: clamp(1.6rem, 4vw, 2.2rem);
    }
    .hero-empty p {
      max-width: 34rem;
      line-height: 1.6;
    }
    .hero-empty .button {
      margin-top: 0.75rem;
    }
    .counts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(8rem, 1fr));
      margin-bottom: 1.25rem;
      border: 1px solid var(--border);
      border-radius: var(--radius);
      background: var(--surface);
      overflow: hidden;
    }
    .count {
      display: grid;
      gap: 0.25rem;
      padding: 1.1rem 1.2rem;
      border-right: 1px solid var(--border);
    }
    .count:last-child {
      border-right: 0;
    }
    .count-value {
      font-size: 1.7rem;
      font-weight: 600;
      line-height: 1;
    }
    .count-label {
      color: var(--faint);
      font-size: 0.78rem;
      font-weight: 600;
      letter-spacing: 0.05em;
      text-transform: uppercase;
    }
    .count-link {
      color: inherit;
      text-decoration: none;
      transition:
        background var(--motion),
        transform var(--motion);
    }
    .count-link:hover {
      background: var(--surface-muted);
    }
    .count-link:hover .count-value {
      color: var(--accent);
    }
    .columns {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(22rem, 100%), 1fr));
      gap: 1.25rem;
      align-items: start;
    }
    .panel {
      padding: 1.4rem;
    }
    .panel-header {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 1rem;
    }
    .panel-header h2 {
      margin: 0 0 0.6rem;
      font-size: 1.25rem;
    }
    .panel-header a {
      font-size: 0.9rem;
      font-weight: 600;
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
      padding: 0.9rem 0.4rem;
      margin: 0 -0.4rem;
      border-bottom: 1px solid var(--border);
      border-radius: var(--radius-sm);
      transition: background var(--motion);
    }
    .rows li:hover {
      background: var(--surface-muted);
    }
    .rows li:last-child {
      border-bottom: 0;
    }
    .row-name {
      color: var(--ink);
      font-weight: 600;
      text-decoration: none;
      transition: color var(--motion);
    }
    .row-name:hover {
      color: var(--accent);
    }
    .row-meta {
      display: block;
      margin-top: 0.25rem;
      font-size: 0.76rem;
    }
    .row-labels {
      display: flex;
      flex-wrap: wrap;
      gap: 0.4rem;
      margin-top: 0.6rem;
    }
    .hero-stats .row-labels {
      margin: 1.1rem 0 1.25rem;
    }
    @media (max-width: 860px) {
      .hero {
        grid-template-columns: 1fr;
      }
      .method-strip {
        margin-top: 0;
      }
    }
    @media (max-width: 720px) {
      .actions .button {
        flex: 1;
      }
      .count {
        border-bottom: 1px solid var(--border);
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
  protected readonly hero = signal<HeroAnalysis | null>(null);
  protected readonly heroLoading = signal(false);
  protected readonly displayedMean = signal(0);
  protected readonly formatDateTime = formatDateTime;
  protected readonly formatNumber = formatNumber;
  private loadGeneration = 0;
  private countUpFrame: number | null = null;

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
      this.hero.set(null);
      this.error.set(null);
      if (userId !== null) {
        this.load();
      } else {
        this.loadGeneration += 1;
        this.loading.set(false);
        this.heroLoading.set(false);
      }
    });
    this.destroyRef.onDestroy(() => this.cancelCountUp());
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
      latestSucceeded: this.analysesApi.list({
        page: 1,
        limit: 1,
        status: 'succeeded',
        sort: '-createdAt',
      }),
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
          this.loadHero(result.latestSucceeded.items[0] ?? null, generation, userId);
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

  private loadHero(
    analysis: AnalysisResponse | null,
    generation: number,
    userId: string | null,
  ): void {
    this.hero.set(null);
    if (analysis === null) {
      this.heroLoading.set(false);
      return;
    }
    this.heroLoading.set(true);
    // The hero degrades to the empty state rather than failing the whole
    // dashboard if the results fetch is unavailable.
    this.analysesApi
      .results(analysis.id)
      .pipe(
        catchError(() => of(null)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((results) => {
        if (generation !== this.loadGeneration || userId !== (this.user()?.id ?? null)) {
          return;
        }
        this.heroLoading.set(false);
        if (results === null) {
          return;
        }
        this.hero.set({ analysis, results });
        this.countUpTo(results.statistics.meanCelsius);
      });
  }

  private countUpTo(target: number): void {
    this.cancelCountUp();
    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion || typeof requestAnimationFrame !== 'function') {
      this.displayedMean.set(target);
      return;
    }
    const durationMs = 650;
    let start: number | null = null;
    const step = (timestamp: number): void => {
      start ??= timestamp;
      const progress = Math.min((timestamp - start) / durationMs, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      this.displayedMean.set(target * eased);
      this.countUpFrame = progress < 1 ? requestAnimationFrame(step) : null;
    };
    this.displayedMean.set(0);
    this.countUpFrame = requestAnimationFrame(step);
  }

  private cancelCountUp(): void {
    if (this.countUpFrame !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this.countUpFrame);
    }
    this.countUpFrame = null;
  }
}
