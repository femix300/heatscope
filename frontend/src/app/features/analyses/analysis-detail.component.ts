import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { RouterLink } from '@angular/router';
import { Subscription } from 'rxjs';

import type { AnalysisResponse, AnalysisResultsResponse } from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import {
  AnalysisStatusComponent,
  DataModeLabelComponent,
} from '../../shared/analysis-status.component';
import {
  dataModeLabel,
  formatDateTime,
  formatNumber,
  stageLabel,
  statusLabel,
} from '../../shared/format';
import {
  exportErrorMessage,
  fallbackExportFilename,
  filenameFromContentDisposition,
  saveBlob,
  type AnalysisExportFormat,
} from './analysis-export';
import { isTerminalStatus, pollAnalysis, stageTimeline } from './analysis-polling';
import { AnalysisHeatmapComponent } from './heatmap.component';
import { bandCountData } from './results-charts';
import { ResultsChartsComponent } from './results-charts.component';

@Component({
  selector: 'app-analysis-detail',
  imports: [
    RouterLink,
    AnalysisStatusComponent,
    DataModeLabelComponent,
    AnalysisHeatmapComponent,
    ResultsChartsComponent,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>{{ analysis()?.name ?? 'Analysis' }}</h1>
          <p>
            <a routerLink="/analyses">Back to analyses</a>
            @if (analysis(); as current) {
              · {{ current.startDate }} to {{ current.endDate }} (UTC) ·
              {{ current.resolutionMeters }} m grid
            }
          </p>
        </div>
        @if (analysis(); as current) {
          <div class="header-labels">
            <app-analysis-status [status]="current.status" />
            <app-data-mode-label [mode]="current.dataMode" />
          </div>
        }
      </header>

      @if (loading()) {
        <section class="card loading-state" aria-live="polite">
          <h2>Loading analysis</h2>
          <p class="muted">Fetching the current status.</p>
          <div class="skeleton-rows" aria-hidden="true">
            <span></span><span></span><span></span>
          </div>
        </section>
      } @else if (error(); as message) {
        <section class="card empty-state">
          <h2>Could not load this analysis</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <button type="button" class="button" (click)="load()">Try again</button>
        </section>
      } @else if (analysis(); as current) {
        @if (current.dataMode === 'synthetic') {
          <p class="alert alert-warning banner" role="alert">
            <strong>Synthetic data.</strong> Every value in this analysis is generated, not
            observed. Do not treat it as a measurement.
          </p>
        } @else if (current.dataMode === 'hybrid') {
          <p class="alert alert-warning banner" role="alert">
            <strong>Hybrid data.</strong> A real archive baseline plus labelled synthetic spatial
            variation. Cell values include the synthetic variation and are not direct observations.
          </p>
        }

        <section class="card panel" aria-labelledby="progress-heading">
          <h2 id="progress-heading">Progress</h2>
          <ol class="timeline">
            @for (step of timeline(); track step.stage) {
              <li [class]="'step step-' + step.state">
                <span class="step-marker" aria-hidden="true"></span>
                <span>
                  {{ step.label }}
                  <span class="sr-only">({{ step.state }})</span>
                </span>
              </li>
            }
          </ol>
          <p class="muted" aria-live="polite">
            Status: {{ statusLabel(current.status) }} · stage:
            {{ stageLabel(current.stage) }}
            @if (!isTerminal(current) && !pollStopped()) {
              · checking for updates every few seconds
            }
          </p>
          @if (pollError(); as message) {
            <p class="alert alert-warning" role="alert">{{ message }}</p>
          }
          @if (current.status === 'failed') {
            <p class="alert alert-error" role="alert">
              This analysis failed.
              {{ current.errorMessage ?? 'No further detail was recorded.' }}
              @if (current.errorCode) {
                ({{ current.errorCode }})
              }
            </p>
          }
          <dl class="facts">
            <div>
              <dt>Data mode</dt>
              <dd>{{ dataModeLabel(current.dataMode) }}</dd>
            </div>
            <div>
              <dt>Date range (UTC)</dt>
              <dd>{{ current.startDate }} to {{ current.endDate }}</dd>
            </div>
            <div>
              <dt>Grid resolution</dt>
              <dd>{{ current.resolutionMeters }} m</dd>
            </div>
            <div>
              <dt>Automatic retries used</dt>
              <dd>{{ current.retryCount }}</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>{{ formatDateTime(current.createdAt) }} UTC</dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd>
                {{
                  current.startedAt ? formatDateTime(current.startedAt) + ' UTC' : 'Not started yet'
                }}
              </dd>
            </div>
            <div>
              <dt>Completed</dt>
              <dd>
                {{
                  current.completedAt
                    ? formatDateTime(current.completedAt) + ' UTC'
                    : 'Not completed yet'
                }}
              </dd>
            </div>
          </dl>
        </section>

        @if (current.status === 'succeeded') {
          <section class="card panel" aria-labelledby="export-heading">
            <h2 id="export-heading">Export</h2>
            <p class="muted">
              Download this analysis, including its statistics, provenance, and grid cells.
              Synthetic and hybrid values stay labelled in the export.
            </p>
            <div class="export-actions">
              <button
                type="button"
                class="button button-secondary"
                [disabled]="downloading() !== null"
                (click)="downloadExport('csv')"
              >
                {{ downloading() === 'csv' ? 'Preparing CSV...' : 'Download CSV' }}
              </button>
              <button
                type="button"
                class="button button-secondary"
                [disabled]="downloading() !== null"
                (click)="downloadExport('json')"
              >
                {{ downloading() === 'json' ? 'Preparing JSON...' : 'Download JSON' }}
              </button>
            </div>
            @if (exportError(); as message) {
              <p class="alert alert-error" role="alert">{{ message }}</p>
            }
          </section>

          @if (resultsLoading()) {
            <section class="card loading-state" aria-live="polite">
              <h2>Loading results</h2>
              <p class="muted">Fetching statistics, provenance, and the heatmap.</p>
              <div class="skeleton-rows" aria-hidden="true">
                <span></span><span></span><span></span>
              </div>
            </section>
          } @else if (resultsError(); as message) {
            <section class="card empty-state">
              <h2>Could not load results</h2>
              <p class="alert alert-error" role="alert">{{ message }}</p>
              <button type="button" class="button" (click)="loadResults()">Try again</button>
            </section>
          } @else if (results(); as result) {
            <section class="card panel" aria-labelledby="results-heading">
              <h2 id="results-heading">Results</h2>
              <p class="muted">
                {{ dataModeLabel(result.dataMode) }}.
                @if (result.provenance.containsSynthetic) {
                  These results contain synthetic values, labelled here and on the map.
                } @else {
                  These results contain no synthetic values.
                }
              </p>

              <dl class="facts stats">
                <div>
                  <dt>Mean temperature (area-weighted)</dt>
                  <dd>{{ formatNumber(result.statistics.meanCelsius) }} °C</dd>
                </div>
                <div>
                  <dt>Minimum cell temperature</dt>
                  <dd>{{ formatNumber(result.statistics.minCelsius) }} °C</dd>
                </div>
                <div>
                  <dt>Maximum cell temperature</dt>
                  <dd>{{ formatNumber(result.statistics.maxCelsius) }} °C</dd>
                </div>
                <div>
                  <dt>Grid cells</dt>
                  <dd>{{ result.statistics.cellCount }}</dd>
                </div>
              </dl>

              <app-analysis-heatmap
                [heatmap]="result.heatmap"
                [dataMode]="result.dataMode"
                [containsSynthetic]="result.provenance.containsSynthetic"
                [heatThresholds]="result.statistics.heatThresholds ?? null"
              />

              <h3>Charts</h3>
              <app-results-charts [statistics]="result.statistics" [dataMode]="result.dataMode" />

              <h3>Results in text</h3>
              <p>
                Across {{ result.statistics.cellCount }} cells, the area-weighted mean temperature
                is {{ formatNumber(result.statistics.meanCelsius) }} °C, ranging from
                {{ formatNumber(result.statistics.minCelsius) }} °C to
                {{ formatNumber(result.statistics.maxCelsius) }} °C.
                {{ dataModeLabel(result.dataMode) }}.
              </p>
              @if (!result.statistics.heatThresholds) {
                <p class="muted">
                  Heat-band thresholds were not recorded for this older analysis, so the table lists
                  bands by name without numeric thresholds.
                </p>
              }
              <div class="table-wrap">
                <table>
                  <caption>
                    Cells per heat band. Counts are numbers of cells, not shares of the area.
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Heat band</th>
                      <th scope="col">Cell mean temperature</th>
                      <th scope="col">Cells</th>
                    </tr>
                  </thead>
                  <tbody>
                    @for (datum of bandCounts(); track datum.band) {
                      <tr>
                        <td>{{ datum.label }}</td>
                        <td>{{ datum.threshold }}</td>
                        <td>{{ datum.count }}</td>
                      </tr>
                    }
                  </tbody>
                </table>
              </div>

              <section class="method-strip" aria-labelledby="provenance-heading">
                <div class="method-head">
                  <p class="method-label">Method</p>
                  <h3 id="provenance-heading">Provenance</h3>
                </div>
                <p class="method-summary">
                  {{ result.provenance.provider }} · {{ result.provenance.dataset }} ·
                  {{ dataModeLabel(result.provenance.dataMode) }} ·
                  {{
                    result.provenance.containsSynthetic
                      ? 'contains synthetic data'
                      : 'no synthetic data'
                  }}
                </p>
                <dl class="facts">
                  <div>
                    <dt>Provider</dt>
                    <dd>{{ result.provenance.provider }}</dd>
                  </div>
                  <div>
                    <dt>Dataset</dt>
                    <dd>{{ result.provenance.dataset }}</dd>
                  </div>
                  <div>
                    <dt>Data mode</dt>
                    <dd>{{ dataModeLabel(result.provenance.dataMode) }}</dd>
                  </div>
                  <div>
                    <dt>Contains synthetic data</dt>
                    <dd>{{ result.provenance.containsSynthetic ? 'Yes' : 'No' }}</dd>
                  </div>
                  <div>
                    <dt>Date range (UTC)</dt>
                    <dd>{{ result.provenance.startDate }} to {{ result.provenance.endDate }}</dd>
                  </div>
                  <div>
                    <dt>Retrieved</dt>
                    <dd>{{ formatDateTime(result.provenance.retrievedAt) }} UTC</dd>
                  </div>
                  <div>
                    <dt>Source resolution</dt>
                    <dd>{{ result.provenance.sourceResolutionMeters }} m</dd>
                  </div>
                  @if (
                    result.provenance.observationCount !== null &&
                    result.provenance.observationCount !== undefined
                  ) {
                    <div>
                      <dt>Hourly observations per cell</dt>
                      <dd>{{ result.provenance.observationCount }}</dd>
                    </div>
                  }
                  <div>
                    <dt>Real baseline from cache</dt>
                    <dd>{{ result.provenance.cacheHit ? 'Yes' : 'No' }}</dd>
                  </div>
                  @if (result.provenance.syntheticSeed !== null) {
                    <div>
                      <dt>Synthetic seed</dt>
                      <dd>{{ result.provenance.syntheticSeed }}</dd>
                    </div>
                  }
                  @if (result.provenance.syntheticVersion !== null) {
                    <div>
                      <dt>Synthetic version</dt>
                      <dd>{{ result.provenance.syntheticVersion }}</dd>
                    </div>
                  }
                  @if (result.provenance.attribution) {
                    <div>
                      <dt>Attribution</dt>
                      <dd>{{ result.provenance.attribution }}</dd>
                    </div>
                  }
                </dl>
              </section>
            </section>
          }
        }
      }
    </main>
  `,
  styles: `
    .header-labels {
      display: flex;
      flex-wrap: wrap;
      gap: 0.45rem;
    }
    .banner {
      margin-bottom: 1rem;
    }
    .panel {
      padding: 1.3rem;
      margin-bottom: 1rem;
    }
    .panel h2 {
      margin-top: 0;
    }
    .timeline {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem 1.4rem;
      margin: 0 0 0.8rem;
      padding: 0;
      list-style: none;
    }
    .step {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      color: var(--muted);
      font-weight: 600;
    }
    .step-marker {
      width: 0.8rem;
      height: 0.8rem;
      border: 2px solid var(--border);
      border-radius: 50%;
      background: var(--surface);
    }
    .step-done {
      color: #166534;
    }
    .step-done .step-marker {
      border-color: #166534;
      background: #166534;
    }
    .step-current {
      color: var(--ink);
    }
    .step-current .step-marker {
      border-color: var(--amber);
      background: #fef3c7;
    }
    .step-failed {
      color: var(--danger);
    }
    .step-failed .step-marker {
      border-color: var(--danger);
      background: var(--danger);
    }
    .facts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(15rem, 100%), 1fr));
      gap: 0.9rem 1.5rem;
      margin: 1rem 0 0;
    }
    .facts dt {
      color: var(--muted);
      font-size: 0.82rem;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .facts dd {
      margin: 0.25rem 0 0;
      overflow-wrap: anywhere;
    }
    .stats dd {
      font-size: 1.35rem;
      font-weight: 750;
    }
    caption {
      padding: 0.6rem 1rem;
      color: var(--muted);
      text-align: left;
    }
    .export-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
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

    .panel {
      padding: clamp(1.3rem, 3.5vw, 2rem);
      margin-bottom: 1.25rem;
    }
    .panel h3 {
      margin: 2rem 0 0.9rem;
      font-size: 1.15rem;
    }
    .step {
      color: var(--hs-muted);
      font-family: var(--hs-mono);
      font-size: 0.85rem;
      font-weight: 500;
    }
    .step-marker {
      border-color: var(--hs-border);
      background: var(--hs-bg);
    }
    .step-done {
      color: var(--hs-accent);
    }
    .step-done .step-marker {
      border-color: var(--hs-accent);
      background: var(--hs-accent);
    }
    .step-current {
      color: var(--hs-text);
    }
    .step-current .step-marker {
      border-color: #f59e0b;
      background: #f59e0b;
    }
    .step-failed {
      color: #ff8a80;
    }
    .step-failed .step-marker {
      border-color: #ef4444;
      background: #ef4444;
    }
    .facts {
      gap: 1.1rem 1.75rem;
    }
    .facts dt {
      color: var(--hs-muted);
      font-family: var(--hs-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.08em;
    }
    .facts dd {
      font-family: var(--hs-mono);
      font-size: 0.95rem;
      line-height: 1.5;
    }
    .stats {
      margin-bottom: 1.75rem;
    }
    .stats dd {
      font-family: var(--hs-display);
      font-size: clamp(1.6rem, 4vw, 2.2rem);
      font-weight: 700;
      letter-spacing: -0.02em;
    }
    /* Saucepin-style method strip: tinted panel, mono label, full data. */
    .method-strip {
      margin-top: 2rem;
      border: 1px solid rgb(232 255 71 / 35%);
      border-radius: 14px;
      padding: clamp(1.2rem, 3vw, 1.75rem);
      background: #191c10;
      background: color-mix(in srgb, var(--hs-accent) 8%, var(--hs-surface));
    }
    .method-head {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 0.5rem 1.25rem;
    }
    .method-label {
      margin: 0;
      color: var(--hs-accent);
      font-family: var(--hs-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.18em;
      text-transform: uppercase;
    }
    .method-head h3 {
      margin: 0;
    }
    .method-summary {
      margin: 0.7rem 0 0;
      color: var(--hs-muted);
      font-family: var(--hs-mono);
      font-size: 0.88rem;
      line-height: 1.6;
      overflow-wrap: anywhere;
    }
    .method-strip .facts {
      margin-top: 1.4rem;
      padding-top: 1.4rem;
      border-top: 1px solid rgb(232 255 71 / 22%);
    }
  `,
})
export class AnalysisDetailComponent implements OnInit {
  readonly analysisId = input.required<string>();

  private readonly analysesApi = inject(AnalysesApiService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly pollError = signal<string | null>(null);
  protected readonly pollStopped = signal(false);
  protected readonly analysis = signal<AnalysisResponse | null>(null);
  protected readonly resultsLoading = signal(false);
  protected readonly resultsError = signal<string | null>(null);
  protected readonly results = signal<AnalysisResultsResponse | null>(null);
  protected readonly downloading = signal<AnalysisExportFormat | null>(null);
  protected readonly exportError = signal<string | null>(null);

  protected readonly statusLabel = statusLabel;
  protected readonly stageLabel = stageLabel;
  protected readonly dataModeLabel = dataModeLabel;
  protected readonly formatDateTime = formatDateTime;
  protected readonly formatNumber = formatNumber;

  protected readonly timeline = computed(() => {
    const current = this.analysis();
    return current ? stageTimeline(current) : [];
  });
  protected readonly bandCounts = computed(() => {
    const result = this.results();
    return result ? bandCountData(result.statistics) : [];
  });

  private polling: Subscription | null = null;
  private resultsRequestedFor: string | null = null;
  private exportGeneration = 0;

  constructor() {
    this.destroyRef.onDestroy(() => this.polling?.unsubscribe());
  }

  ngOnInit(): void {
    this.load();
  }

  protected isTerminal(analysis: AnalysisResponse): boolean {
    return isTerminalStatus(analysis.status);
  }

  protected load(): void {
    this.polling?.unsubscribe();
    this.loading.set(true);
    this.error.set(null);
    this.pollError.set(null);
    this.pollStopped.set(false);
    this.polling = pollAnalysis(() => this.analysesApi.get(this.analysisId()), {
      onPollError: () => {
        this.pollError.set(
          'A status check failed, so the status below may be out of date. Checking again.',
        );
      },
    })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (analysis) => {
          this.analysis.set(analysis);
          this.loading.set(false);
          this.pollError.set(null);
          if (analysis.status === 'succeeded' && this.resultsRequestedFor !== analysis.id) {
            this.loadResults();
          }
        },
        error: (error: unknown) => {
          this.loading.set(false);
          if (this.analysis()) {
            // A permanent failure after a successful load: keep the last
            // known status visible, labelled stale, instead of replacing
            // it with a bare error page.
            this.pollStopped.set(true);
            this.pollError.set(
              `Status checks stopped: ${apiErrorMessage(error, 'the analysis could not be loaded.')} The status below may be out of date. Reload the page to try again.`,
            );
          } else {
            this.error.set(apiErrorMessage(error, 'Could not load this analysis. Try again.'));
          }
        },
      });
  }

  protected loadResults(): void {
    const id = this.analysisId();
    this.resultsRequestedFor = id;
    this.resultsLoading.set(true);
    this.resultsError.set(null);
    this.analysesApi
      .results(id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (results) => {
          this.results.set(results);
          this.resultsLoading.set(false);
        },
        error: (error: unknown) => {
          // Allow the manual retry to request results again.
          this.resultsRequestedFor = null;
          this.resultsError.set(apiErrorMessage(error, 'Could not load results. Try again.'));
          this.resultsLoading.set(false);
        },
      });
  }

  protected downloadExport(format: AnalysisExportFormat): void {
    if (this.downloading() !== null) {
      return;
    }
    const id = this.analysisId();
    const generation = ++this.exportGeneration;
    this.downloading.set(format);
    this.exportError.set(null);
    this.analysesApi
      .exportAnalysis(id, format)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (response) => {
          this.downloading.set(null);
          if (!response.body) {
            this.exportError.set(`The ${format.toUpperCase()} export came back empty. Try again.`);
            return;
          }
          const filename =
            filenameFromContentDisposition(response.headers.get('Content-Disposition')) ??
            fallbackExportFilename(id, format);
          saveBlob(response.body, filename);
        },
        error: (error: unknown) => {
          this.downloading.set(null);
          // Blob error bodies need reading before the server message is
          // visible; exportErrorMessage falls back when there is none.
          void exportErrorMessage(
            error,
            `Could not download the ${format.toUpperCase()} export. Try again.`,
          ).then((message) => {
            if (generation === this.exportGeneration) {
              this.exportError.set(message);
            }
          });
        },
      });
  }
}
