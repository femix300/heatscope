import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { EMPTY, Subject, catchError, finalize, switchMap } from 'rxjs';

import type {
  AnalysisResponse,
  AnalysisStatus,
  AreaResponse,
  PaginationMetaModel,
} from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AnalysesApiService, AnalysisListQuery } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import {
  AnalysisStatusComponent,
  DataModeLabelComponent,
} from '../../shared/analysis-status.component';
import { formatDateTime, stageLabel, statusLabel } from '../../shared/format';
import { PaginationControlsComponent } from '../../shared/pagination-controls.component';

type AnalysisSort = NonNullable<AnalysisListQuery['sort']>;

const PAGE_LIMIT = 20;
const AREA_FILTER_LIMIT = 100;

@Component({
  selector: 'app-analysis-list',
  imports: [
    RouterLink,
    AnalysisStatusComponent,
    DataModeLabelComponent,
    PaginationControlsComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>Analyses</h1>
          <p>
            Every heat analysis you have submitted, {{ sortDescription() }}. Synthetic and hybrid
            results are labelled in the data mode column.
          </p>
        </div>
        <a class="button" routerLink="/analyses/new">New analysis</a>
      </header>

      <form class="toolbar" aria-label="Filter analyses" (submit)="$event.preventDefault()">
        <div class="field">
          <label for="status-filter">Status</label>
          <select id="status-filter" [value]="statusFilter()" (change)="onStatusChange($event)">
            <option value="">All statuses</option>
            @for (status of statuses; track status) {
              <option [value]="status">{{ statusLabel(status) }}</option>
            }
          </select>
        </div>
        <div class="field">
          <label for="area-filter">Area</label>
          <select id="area-filter" [value]="areaFilter()" (change)="onAreaChange($event)">
            <option value="">All areas</option>
            @for (area of areas(); track area.id) {
              <option [value]="area.id">{{ area.name }}</option>
            }
          </select>
          @if (areasTruncated()) {
            <span class="hint">
              Showing the first {{ areaFilterLimit }} areas by name; areas later in the alphabet are
              not in this filter.
            </span>
          }
          @if (areasError(); as message) {
            <span class="field-error" role="alert">{{ message }}</span>
          }
        </div>
        <div class="field">
          <label for="sort-select">Sort by</label>
          <select id="sort-select" [value]="sort()" (change)="onSortChange($event)">
            <option value="-createdAt">Newest first</option>
            <option value="createdAt">Oldest first</option>
            <option value="name">Name A to Z</option>
            <option value="-name">Name Z to A</option>
            <option value="status">Status A to Z</option>
            <option value="-status">Status Z to A</option>
          </select>
        </div>
      </form>

      @if (loading()) {
        <section class="card loading-state" aria-live="polite">
          <h2>Loading analyses</h2>
          <p class="muted">Fetching your analysis history.</p>
          <div class="skeleton-rows" aria-hidden="true">
            <span></span><span></span><span></span>
          </div>
        </section>
      } @else if (error(); as message) {
        <section class="card empty-state">
          <h2>Could not load analyses</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <button type="button" class="button" (click)="reload()">Try again</button>
        </section>
      } @else if (analyses().length === 0) {
        <section class="card empty-state">
          @if (pagination(); as page) {
            @if (page.total > 0) {
              <h2>No analyses on this page</h2>
              <p class="muted">
                This page is empty, but {{ page.total }} analyses match. Go back a page to see them.
              </p>
              <button type="button" class="button" (click)="onPageChange(1)">
                Go to the first page
              </button>
            } @else if (hasFilters()) {
              <h2>No analyses match these filters</h2>
              <p class="muted">Try a different status or area.</p>
              <button type="button" class="button button-secondary" (click)="clearFilters()">
                Clear filters
              </button>
            } @else {
              <h2>No analyses yet</h2>
              <p class="muted">Submit an analysis over one of your areas to see it here.</p>
              <a class="button" routerLink="/analyses/new">New analysis</a>
            }
          }
        </section>
        @if (pagination(); as page) {
          @if (page.total > 0) {
            <app-pagination-controls [pagination]="page" (pageChange)="onPageChange($event)" />
          }
        }
      } @else {
        <section class="card">
          <div class="table-wrap">
            <table>
              <caption class="sr-only">
                Analysis history with status, data mode, date range, resolution, and creation time
              </caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Status</th>
                  <th scope="col">Data mode</th>
                  <th scope="col">Area</th>
                  <th scope="col">Dates (UTC)</th>
                  <th scope="col">Resolution</th>
                  <th scope="col">Created (UTC)</th>
                </tr>
              </thead>
              <tbody>
                @for (analysis of analyses(); track analysis.id) {
                  <tr>
                    <td>
                      <a [routerLink]="['/analyses', analysis.id]">{{ analysis.name }}</a>
                    </td>
                    <td>
                      <app-analysis-status [status]="analysis.status" />
                      <span class="muted stage">{{ stageLabel(analysis.stage) }} stage</span>
                    </td>
                    <td><app-data-mode-label [mode]="analysis.dataMode" /></td>
                    <td>{{ areaName(analysis.areaId) }}</td>
                    <td>{{ analysis.startDate }} to {{ analysis.endDate }}</td>
                    <td>{{ analysis.resolutionMeters }} m</td>
                    <td>{{ formatDateTime(analysis.createdAt) }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        </section>
        @if (pagination(); as page) {
          <app-pagination-controls [pagination]="page" (pageChange)="onPageChange($event)" />
        }
      }
    </main>
  `,
  styles: `
    .stage {
      display: block;
      margin-top: 0.3rem;
      font-size: 0.85rem;
    }
    /* Page tokens alias the foundation variables, with dark fallbacks so
       these pages stay legible if rendered without the global sheet. */
    :host {
      --hs-bg: var(--bg, #0a0a0a);
      --hs-surface: var(--surface, #141414);
      --hs-text: var(--text, var(--ink, #f0f0f0));
      --hs-muted: var(--muted, #b8b8b8);
      --hs-accent: var(--accent, #e8ff47);
      --hs-border: var(--border, #2a2a2a);
      --hs-display: var(--font-display, 'Bricolage Grotesque', Inter, system-ui, sans-serif);
      --hs-body: var(--font-body, Inter, system-ui, sans-serif);
      --hs-mono: var(--font-mono, 'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace);
      /* Legacy names still referenced by the rules above. */
      --ink: var(--hs-text);
      --teal: var(--hs-accent);
      --teal-dark: var(--hs-accent);
      --amber: #f59e0b;
      --danger: #ff8a80;
      --surface-muted: #1c1c1c;
      --focus: var(--hs-accent);
      display: block;
      background: var(--hs-bg);
      color: var(--hs-text);
      font-family: var(--hs-body);
    }
    .page-header {
      align-items: flex-end;
    }
    .muted,
    .hint {
      color: var(--hs-muted);
    }
    .danger-text {
      color: #ff8a80;
    }
    .button-secondary.danger-text:hover:not(:disabled) {
      border-color: #ef4444;
      color: #ff8a80;
    }
    input[type='checkbox'],
    input[type='radio'] {
      accent-color: var(--hs-accent);
    }
    .alert {
      border-radius: 14px;
      animation: hs-slide-in 200ms ease-out both;
    }
    .empty-state,
    .loading-state {
      padding: clamp(2rem, 6vw, 3.5rem) clamp(1.25rem, 4vw, 2.5rem);
      text-align: left;
    }
    .empty-state {
      border-style: dashed;
    }
    .empty-state h2,
    .empty-state h3,
    .loading-state h2,
    .loading-state h3 {
      font-size: 1.4rem;
    }
    .empty-state p,
    .loading-state p {
      max-width: 38rem;
      line-height: 1.6;
    }
    .skeleton-rows {
      display: grid;
      gap: 0.65rem;
      max-width: 34rem;
      margin-top: 1.75rem;
    }
    .skeleton-rows span {
      height: 0.85rem;
      border-radius: 999px;
      background: #262626;
      animation: hs-pulse 1.4s ease-in-out infinite;
    }
    .skeleton-rows span:nth-child(2) {
      width: 72%;
      animation-delay: 150ms;
    }
    .skeleton-rows span:nth-child(3) {
      width: 48%;
      animation-delay: 300ms;
    }
    th {
      /* Muted, not faint: small mono headers still need AA contrast. */
      color: var(--hs-muted);
    }
    code {
      font-family: var(--hs-mono);
    }
    @keyframes hs-slide-in {
      from {
        opacity: 0;
        transform: translateY(6px);
      }
    }
    @keyframes hs-pulse {
      50% {
        opacity: 0.45;
      }
    }
    @media (max-width: 720px) {
      .page-header {
        align-items: stretch;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .alert,
      .skeleton-rows span {
        animation: none !important;
      }
    }

    .stage {
      font-family: var(--hs-mono);
      font-size: 0.78rem;
    }
    td a {
      font-weight: 650;
    }
  `,
})
export class AnalysisListComponent implements OnInit {
  private readonly analysesApi = inject(AnalysesApiService);
  private readonly areasApi = inject(AreasApiService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly queries = new Subject<AnalysisListQuery>();

  protected readonly statuses: readonly AnalysisStatus[] = [
    'queued',
    'running',
    'succeeded',
    'failed',
  ];
  protected readonly areaFilterLimit = AREA_FILTER_LIMIT;
  protected readonly statusLabel = statusLabel;
  protected readonly stageLabel = stageLabel;
  protected readonly formatDateTime = formatDateTime;

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly analyses = signal<AnalysisResponse[]>([]);
  protected readonly pagination = signal<PaginationMetaModel | null>(null);
  protected readonly areas = signal<AreaResponse[]>([]);
  protected readonly areasTotal = signal(0);
  protected readonly areasError = signal<string | null>(null);
  protected readonly statusFilter = signal<AnalysisStatus | ''>('');
  protected readonly areaFilter = signal('');
  protected readonly sort = signal<AnalysisSort>('-createdAt');
  protected readonly page = signal(1);

  protected readonly areasTruncated = computed(() => this.areasTotal() > AREA_FILTER_LIMIT);
  protected readonly hasFilters = computed(
    () => this.statusFilter() !== '' || this.areaFilter() !== '',
  );
  private readonly areaNames = computed(
    () => new Map(this.areas().map((area) => [area.id, area.name])),
  );
  // Names for areas outside the filter list, fetched per distinct id so the
  // history column never mislabels them.
  private readonly resolvedAreaNames = signal<ReadonlyMap<string, string>>(new Map());
  private readonly pendingAreaNames = signal<ReadonlySet<string>>(new Set());
  private readonly attemptedAreaNames = new Set<string>();

  protected readonly sortDescription = computed(() => {
    switch (this.sort()) {
      case '-createdAt':
        return 'newest first';
      case 'createdAt':
        return 'oldest first';
      case 'name':
        return 'sorted by name, A to Z';
      case '-name':
        return 'sorted by name, Z to A';
      case 'status':
        return 'sorted by status, A to Z';
      case '-status':
        return 'sorted by status, Z to A';
    }
  });

  ngOnInit(): void {
    this.queries
      .pipe(
        // Errors are handled per query so a retry can reuse this stream.
        switchMap((query) =>
          this.analysesApi.list(query).pipe(
            catchError((error: unknown) => {
              this.error.set(apiErrorMessage(error, 'Could not load analyses. Try again.'));
              this.loading.set(false);
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((result) => {
        const { pagination } = result;
        if (result.items.length === 0 && pagination.total > 0 && pagination.page > 1) {
          // The page emptied under us (deletions elsewhere, or a stale
          // page number): step back to the last page that has items
          // instead of stranding the user on an empty page.
          const lastPage = Math.max(1, pagination.totalPages);
          const target = Math.min(pagination.page - 1, lastPage);
          if (target !== this.page()) {
            this.page.set(target);
            this.reload();
            return;
          }
        }
        this.analyses.set(result.items);
        this.pagination.set(pagination);
        this.loading.set(false);
        this.resolveMissingAreaNames();
      });
    this.loadAreas();
    this.reload();
  }

  protected areaName(areaId: string): string {
    const known = this.areaNames().get(areaId) ?? this.resolvedAreaNames().get(areaId);
    if (known !== undefined) {
      return known;
    }
    return this.pendingAreaNames().has(areaId) ? 'Loading area name' : 'Area unavailable';
  }

  private resolveMissingAreaNames(): void {
    const missing = new Set<string>();
    for (const analysis of this.analyses()) {
      if (
        !this.areaNames().has(analysis.areaId) &&
        !this.resolvedAreaNames().has(analysis.areaId) &&
        !this.attemptedAreaNames.has(analysis.areaId)
      ) {
        missing.add(analysis.areaId);
      }
    }
    for (const areaId of missing) {
      this.attemptedAreaNames.add(areaId);
      this.pendingAreaNames.update((pending) => new Set(pending).add(areaId));
      this.areasApi
        .get(areaId)
        .pipe(
          finalize(() =>
            this.pendingAreaNames.update((pending) => {
              const next = new Set(pending);
              next.delete(areaId);
              return next;
            }),
          ),
          takeUntilDestroyed(this.destroyRef),
        )
        .subscribe({
          next: (area) =>
            this.resolvedAreaNames.update((names) => new Map(names).set(area.id, area.name)),
          // A deleted or unreachable area stays 'Area unavailable' rather
          // than borrowing another area's name. Clearing the attempt lets
          // the next history load retry a transient failure.
          error: () => this.attemptedAreaNames.delete(areaId),
        });
    }
  }

  protected onStatusChange(event: Event): void {
    this.statusFilter.set((event.target as HTMLSelectElement).value as AnalysisStatus | '');
    this.page.set(1);
    this.reload();
  }

  protected onAreaChange(event: Event): void {
    this.areaFilter.set((event.target as HTMLSelectElement).value);
    this.page.set(1);
    this.reload();
  }

  protected onSortChange(event: Event): void {
    this.sort.set((event.target as HTMLSelectElement).value as AnalysisSort);
    this.page.set(1);
    this.reload();
  }

  protected onPageChange(page: number): void {
    this.page.set(page);
    this.reload();
  }

  protected clearFilters(): void {
    this.statusFilter.set('');
    this.areaFilter.set('');
    this.page.set(1);
    this.reload();
  }

  protected reload(): void {
    this.loading.set(true);
    this.error.set(null);
    const query: AnalysisListQuery = {
      page: this.page(),
      limit: PAGE_LIMIT,
      sort: this.sort(),
      ...(this.statusFilter() ? { status: this.statusFilter() as AnalysisStatus } : {}),
      ...(this.areaFilter() ? { areaId: this.areaFilter() } : {}),
    };
    this.queries.next(query);
  }

  private loadAreas(): void {
    this.areasApi
      .list({ page: 1, limit: AREA_FILTER_LIMIT, sort: 'name' })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.areas.set(result.items);
          this.areasTotal.set(result.pagination.total);
        },
        error: (error: unknown) => {
          this.areasError.set(apiErrorMessage(error, 'Could not load areas for the filter.'));
        },
      });
  }
}
