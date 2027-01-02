import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Subscription, finalize, forkJoin, of } from 'rxjs';

import type { AreaResponse } from '../../api/generated/types.gen';
import { apiErrorMessage, httpStatus } from '../../core/api-error';
import { AreasApiService } from '../../core/api/areas-api.service';
import { DataModeLabelComponent } from '../../shared/analysis-status.component';
import { conditionSummary, dataModeNote, metricLabel, operatorLabel } from './monitoring-format';
import {
  MAX_COOLDOWN_MINUTES,
  MAX_NAME_LENGTH,
  MAX_RESOLUTION_METERS,
  MAX_THRESHOLD_CELSIUS,
  MAX_WINDOW_DAYS,
  MIN_COOLDOWN_MINUTES,
  MIN_RESOLUTION_METERS,
  MIN_THRESHOLD_CELSIUS,
  MIN_WINDOW_DAYS,
  applyMonitoringServerErrors,
  cooldownValidator,
  monitoringControlErrorMessage,
  resolutionValidator,
  thresholdValidator,
  monitoringNameValidator,
  windowDaysValidator,
} from './monitoring-form';
import { MonitoringApiService } from './monitoring-api.service';
import type {
  MonitoringDataMode,
  MonitoringMetric,
  MonitoringOperator,
  MonitoringRule,
  MonitoringRuleWrite,
} from './monitoring.models';

const AREA_SELECT_LIMIT = 100;

const ERROR_IDS = {
  name: 'rule-name-error',
  areaId: 'rule-area-error',
  metric: 'rule-metric-error',
  operator: 'rule-operator-error',
  thresholdCelsius: 'rule-threshold-error',
  windowDays: 'rule-window-error',
  dataMode: 'rule-data-mode-error',
  resolutionMeters: 'rule-resolution-error',
  cooldownMinutes: 'rule-cooldown-error',
  isActive: 'rule-active-error',
} as const;

@Component({
  selector: 'app-monitoring-rule-form',
  imports: [ReactiveFormsModule, RouterLink, DataModeLabelComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>{{ editing() ? 'Edit monitoring rule' : 'New monitoring rule' }}</h1>
          <p>
            A rule checks one area on a schedule and raises an in-app alert when its condition is
            met. Real and hybrid evaluation uses the latest available lag-safe archive window, not
            live satellite data, so the newest days are not included until the archive catches up.
            Synthetic windows end today (UTC) and are labelled synthetic.
          </p>
        </div>
        <a
          class="button button-secondary"
          routerLink="/monitoring"
          [attr.aria-disabled]="saving() ? 'true' : null"
          >All monitoring</a
        >
      </header>

      @if (loading()) {
        <section class="card loading-state" aria-live="polite">
          <h2>Loading</h2>
          <p class="muted">Fetching your areas{{ editing() ? ' and the rule' : '' }}.</p>
          <div class="skeleton-rows" aria-hidden="true">
            <span></span><span></span><span></span>
          </div>
        </section>
      } @else if (loadError(); as message) {
        <section class="card empty-state">
          <h2>{{ notFound() ? 'Rule not found' : 'Could not load the form' }}</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          @if (notFound()) {
            <a class="button" routerLink="/monitoring">Back to monitoring</a>
          } @else {
            <button type="button" class="button" (click)="load()">Try again</button>
          }
        </section>
      } @else if (areas().length === 0 && !selectedAreaId()) {
        <section class="card empty-state">
          <h2>Create an area first</h2>
          <p class="muted">A monitoring rule watches an area polygon, and you have none yet.</p>
          <a class="button" routerLink="/areas/new">Create area</a>
        </section>
      } @else {
        <form class="card form-card" [formGroup]="form" (ngSubmit)="submit()" novalidate>
          @if (formError(); as message) {
            <p class="alert alert-error" role="alert">{{ message }}</p>
          }

          <div class="field">
            <label for="rule-name">Name</label>
            <input
              id="rule-name"
              type="text"
              formControlName="name"
              [attr.maxlength]="maxNameLength"
              autocomplete="off"
              [attr.aria-invalid]="errorFor('name') ? 'true' : null"
              [attr.aria-describedby]="describedBy('name', 'rule-name-hint')"
            />
            <span class="hint" id="rule-name-hint">Up to {{ maxNameLength }} characters.</span>
            @if (errorFor('name'); as message) {
              <span class="field-error" role="alert" id="rule-name-error">{{ message }}</span>
            }
          </div>

          <div class="field">
            <label for="rule-area">Area</label>
            <select
              id="rule-area"
              formControlName="areaId"
              [attr.aria-invalid]="errorFor('areaId') ? 'true' : null"
              [attr.aria-describedby]="describedBy('areaId')"
            >
              <option value="">Choose an area</option>
              @for (area of areas(); track area.id) {
                <option [value]="area.id">{{ area.name }}</option>
              }
              @if (selectedAreaMissing()) {
                <option [value]="selectedAreaId() ?? ''">{{ selectedAreaName() }}</option>
              }
            </select>
            @if (areasTruncated()) {
              <span class="hint">
                Showing the first {{ areaSelectLimit }} areas by name. If yours is not listed,
                <a routerLink="/areas">open the areas page</a> and use Monitor on that area to start
                a rule for it.
              </span>
            }
            <span class="hint"
              >Need a different polygon? <a routerLink="/areas/new">Create a new area</a></span
            >
            @if (errorFor('areaId'); as message) {
              <span class="field-error" role="alert" id="rule-area-error">{{ message }}</span>
            }
          </div>

          <div class="field-row">
            <div class="field">
              <label for="rule-metric">Metric</label>
              <select
                id="rule-metric"
                formControlName="metric"
                [attr.aria-invalid]="errorFor('metric') ? 'true' : null"
                [attr.aria-describedby]="describedBy('metric')"
              >
                @for (metric of metrics; track metric) {
                  <option [value]="metric">{{ metricLabel(metric) }}</option>
                }
              </select>
              @if (errorFor('metric'); as message) {
                <span class="field-error" role="alert" id="rule-metric-error">{{ message }}</span>
              }
            </div>
            <div class="field">
              <label for="rule-operator">Condition</label>
              <select
                id="rule-operator"
                formControlName="operator"
                [attr.aria-invalid]="errorFor('operator') ? 'true' : null"
                [attr.aria-describedby]="describedBy('operator')"
              >
                @for (operator of operators; track operator) {
                  <option [value]="operator">{{ operatorLabel(operator) }}</option>
                }
              </select>
              @if (errorFor('operator'); as message) {
                <span class="field-error" role="alert" id="rule-operator-error">{{ message }}</span>
              }
            </div>
            <div class="field">
              <label for="rule-threshold">Threshold (°C)</label>
              <input
                id="rule-threshold"
                type="number"
                formControlName="thresholdCelsius"
                [min]="minThreshold"
                [max]="maxThreshold"
                step="0.1"
                inputmode="decimal"
                [attr.aria-invalid]="errorFor('thresholdCelsius') ? 'true' : null"
                [attr.aria-describedby]="describedBy('thresholdCelsius', 'threshold-hint')"
              />
              <span class="hint" id="threshold-hint">
                Between {{ minThreshold }} and {{ maxThreshold }} °C.
              </span>
              @if (errorFor('thresholdCelsius'); as message) {
                <span class="field-error" role="alert" id="rule-threshold-error">{{
                  message
                }}</span>
              }
            </div>
          </div>

          @if (conditionPreview(); as preview) {
            <p class="alert alert-warning" role="status">Alert when: {{ preview }}.</p>
          }

          <div class="field-row">
            <div class="field">
              <label for="rule-window">Window (days)</label>
              <input
                id="rule-window"
                type="number"
                formControlName="windowDays"
                [min]="minWindowDays"
                [max]="maxWindowDays"
                step="1"
                inputmode="numeric"
                [attr.aria-invalid]="errorFor('windowDays') ? 'true' : null"
                [attr.aria-describedby]="describedBy('windowDays', 'window-hint')"
              />
              <span class="hint" id="window-hint">
                Latest {{ minWindowDays }} to {{ maxWindowDays }} days. Real and hybrid windows end
                at the newest lag-safe archive date; synthetic windows end today (UTC).
              </span>
              @if (errorFor('windowDays'); as message) {
                <span class="field-error" role="alert" id="rule-window-error">{{ message }}</span>
              }
            </div>
            <div class="field">
              <label for="rule-resolution">Grid resolution (metres)</label>
              <input
                id="rule-resolution"
                type="number"
                formControlName="resolutionMeters"
                [min]="minResolution"
                [max]="maxResolution"
                step="1"
                inputmode="numeric"
                [attr.aria-invalid]="errorFor('resolutionMeters') ? 'true' : null"
                [attr.aria-describedby]="describedBy('resolutionMeters', 'rule-resolution-hint')"
              />
              <span class="hint" id="rule-resolution-hint">
                Whole number from {{ minResolution }} to {{ maxResolution }}.
              </span>
              @if (errorFor('resolutionMeters'); as message) {
                <span class="field-error" role="alert" id="rule-resolution-error">{{
                  message
                }}</span>
              }
            </div>
            <div class="field">
              <label for="rule-cooldown">Cooldown (minutes)</label>
              <input
                id="rule-cooldown"
                type="number"
                formControlName="cooldownMinutes"
                [min]="minCooldown"
                [max]="maxCooldown"
                step="1"
                inputmode="numeric"
                [attr.aria-invalid]="errorFor('cooldownMinutes') ? 'true' : null"
                [attr.aria-describedby]="describedBy('cooldownMinutes', 'cooldown-hint')"
              />
              <span class="hint" id="cooldown-hint">
                Minimum gap before this rule can alert again. 360 is 6 hours; 0 means no cooldown.
              </span>
              @if (errorFor('cooldownMinutes'); as message) {
                <span class="field-error" role="alert" id="rule-cooldown-error">{{ message }}</span>
              }
            </div>
          </div>

          <fieldset class="field mode-fieldset" [attr.aria-describedby]="describedBy('dataMode')">
            <legend>Data mode</legend>
            @for (mode of dataModes; track mode) {
              <label class="mode-option">
                <input type="radio" formControlName="dataMode" [value]="mode" />
                <span>
                  <app-data-mode-label [mode]="mode" />
                  <span class="hint mode-explanation">{{ dataModeNote(mode) }}</span>
                </span>
              </label>
            }
            @if (errorFor('dataMode'); as message) {
              <span class="field-error" role="alert" id="rule-data-mode-error">{{ message }}</span>
            }
          </fieldset>

          <div class="field toggle-field">
            <label class="toggle-label" for="rule-active">
              <input
                id="rule-active"
                type="checkbox"
                formControlName="isActive"
                [attr.aria-describedby]="describedBy('isActive')"
              />
              <span>
                <strong>Active</strong>
                <span class="hint mode-explanation">
                  Active rules are evaluated on the schedule. Paused rules keep their history but
                  are not evaluated until reactivated.
                </span>
              </span>
            </label>
            @if (errorFor('isActive'); as message) {
              <span class="field-error" role="alert" id="rule-active-error">{{ message }}</span>
            }
          </div>

          <div class="form-actions">
            <button type="submit" class="button" [disabled]="saving()">
              {{ saving() ? 'Saving...' : editing() ? 'Save rule' : 'Create rule' }}
            </button>
            <a
              class="button button-secondary"
              routerLink="/monitoring"
              [attr.aria-disabled]="saving() ? 'true' : null"
              >Cancel</a
            >
          </div>
        </form>
      }
    </main>
  `,
  styles: `
    .form-card {
      max-width: 48rem;
      padding: 1.4rem;
    }
    .field-row {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(13rem, 100%), 1fr));
      gap: 1rem;
    }
    .mode-fieldset {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1rem;
    }
    .mode-fieldset legend {
      padding: 0 0.35rem;
      font-weight: 700;
    }
    .mode-option,
    .toggle-label {
      display: flex;
      align-items: flex-start;
      gap: 0.6rem;
      padding: 0.55rem 0;
      font-weight: 400;
      cursor: pointer;
    }
    .mode-option input,
    .toggle-label input {
      margin-top: 0.25rem;
    }
    .mode-explanation {
      display: block;
      margin-top: 0.15rem;
    }
    .form-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
      margin-top: 1.2rem;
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

    .form-card {
      max-width: 48rem;
      margin-inline: auto;
      padding: clamp(1.4rem, 4vw, 2.25rem);
    }
    .mode-fieldset,
    .coordinate-entry {
      border: 1px solid var(--hs-border);
      border-radius: 14px;
      padding: 1.1rem;
    }
    .mode-option,
    .toggle-label {
      border: 1px solid transparent;
      border-radius: 14px;
      padding: 0.8rem 0.9rem;
      transition:
        border-color 150ms ease,
        background-color 150ms ease;
    }
    .mode-option:hover,
    .toggle-label:hover {
      border-color: var(--hs-border);
    }
    /* Checked state must not rely on the radio dot alone. */
    .mode-option:has(input:checked),
    .toggle-label:has(input:checked) {
      border-color: var(--hs-accent);
      background: rgb(232 255 71 / 8%);
    }
    .form-actions {
      gap: 0.75rem;
      margin-top: 1.5rem;
    }

    .alert-warning[role='status'] {
      font-family: var(--hs-mono);
      font-size: 0.92rem;
    }
  `,
})
export class MonitoringRuleFormComponent implements OnInit {
  private readonly areasApi = inject(AreasApiService);
  private readonly monitoringApi = inject(MonitoringApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly maxNameLength = MAX_NAME_LENGTH;
  protected readonly minThreshold = MIN_THRESHOLD_CELSIUS;
  protected readonly maxThreshold = MAX_THRESHOLD_CELSIUS;
  protected readonly minWindowDays = MIN_WINDOW_DAYS;
  protected readonly maxWindowDays = MAX_WINDOW_DAYS;
  protected readonly minResolution = MIN_RESOLUTION_METERS;
  protected readonly maxResolution = MAX_RESOLUTION_METERS;
  protected readonly minCooldown = MIN_COOLDOWN_MINUTES;
  protected readonly maxCooldown = MAX_COOLDOWN_MINUTES;
  protected readonly areaSelectLimit = AREA_SELECT_LIMIT;
  protected readonly metrics: readonly MonitoringMetric[] = [
    'mean_temperature',
    'max_temperature',
    'min_temperature',
  ];
  protected readonly operators: readonly MonitoringOperator[] = ['gt', 'gte', 'lt', 'lte'];
  protected readonly dataModes: readonly MonitoringDataMode[] = ['hybrid', 'real', 'synthetic'];
  protected readonly metricLabel = metricLabel;
  protected readonly operatorLabel = operatorLabel;
  protected readonly dataModeNote = dataModeNote;

  protected readonly loading = signal(true);
  protected readonly loadError = signal<string | null>(null);
  protected readonly notFound = signal(false);
  protected readonly areas = signal<AreaResponse[]>([]);
  protected readonly areasTotal = signal(0);
  protected readonly saving = signal(false);
  protected readonly formError = signal<string | null>(null);
  protected readonly editing = signal(false);
  protected readonly selectedAreaId = signal<string | null>(
    this.route.snapshot.queryParamMap.get('areaId'),
  );
  protected readonly existingRule = signal<MonitoringRule | null>(null);
  private ruleId: string | null = null;
  private loadGeneration = 0;
  private saveSubscription: Subscription | null = null;
  private saveSucceeded = false;

  protected readonly form = new FormGroup({
    name: new FormControl('', { nonNullable: true, validators: [monitoringNameValidator] }),
    areaId: new FormControl(this.selectedAreaId() ?? '', {
      nonNullable: true,
      validators: [Validators.required],
    }),
    metric: new FormControl<MonitoringMetric>('mean_temperature', {
      nonNullable: true,
      validators: [Validators.required],
    }),
    operator: new FormControl<MonitoringOperator>('gt', {
      nonNullable: true,
      validators: [Validators.required],
    }),
    thresholdCelsius: new FormControl<number | null>(33, { validators: [thresholdValidator] }),
    windowDays: new FormControl<number | null>(7, { validators: [windowDaysValidator] }),
    dataMode: new FormControl<MonitoringDataMode>('hybrid', {
      nonNullable: true,
      validators: [Validators.required],
    }),
    resolutionMeters: new FormControl<number | null>(500, {
      validators: [resolutionValidator],
    }),
    cooldownMinutes: new FormControl<number | null>(360, { validators: [cooldownValidator] }),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  ngOnInit(): void {
    this.clearServerErrorOnEdit();
    this.form.controls.areaId.valueChanges
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((areaId) => this.selectedAreaId.set(areaId || null));
    this.route.paramMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const nextRuleId = params.get('ruleId');
      if (nextRuleId !== this.ruleId && this.saving()) {
        // Route reuse mid-save: abandon the old save so its completion
        // cannot navigate or write errors onto the new rule's form.
        this.saveSubscription?.unsubscribe();
        this.saveSubscription = null;
        this.saving.set(false);
        this.form.enable({ emitEvent: false });
      }
      this.ruleId = nextRuleId;
      this.editing.set(this.ruleId !== null);
      this.load();
    });
  }

  /** The route guard blocks leaving while a save is in flight. */
  canLeave(): boolean {
    return !this.saving() || this.saveSucceeded;
  }

  protected areasTruncated(): boolean {
    return this.areasTotal() > AREA_SELECT_LIMIT;
  }

  protected selectedAreaMissing(): boolean {
    const selected = this.selectedAreaId();
    if (selected === null || this.areas().some((area) => area.id === selected)) {
      return false;
    }
    // Only keep an off-list option when it is known to be real: the
    // edited rule's own area, or a linked area beyond the first page.
    // A bogus ?areaId= gets no phantom option.
    const rule = this.existingRule();
    return (rule !== null && rule.areaId === selected) || this.areasTruncated();
  }

  protected selectedAreaName(): string {
    const rule = this.existingRule();
    return rule && rule.areaId === this.selectedAreaId()
      ? rule.areaName
      : `Selected area (not in the first ${AREA_SELECT_LIMIT})`;
  }

  protected conditionPreview(): string | null {
    const value = this.form.getRawValue();
    if (
      value.thresholdCelsius === null ||
      Number.isNaN(value.thresholdCelsius) ||
      value.windowDays === null ||
      Number.isNaN(value.windowDays)
    ) {
      return null;
    }
    const areaName =
      this.areas().find((area) => area.id === value.areaId)?.name ??
      (this.selectedAreaMissing() ? this.selectedAreaName() : undefined);
    return conditionSummary({
      metric: value.metric,
      operator: value.operator,
      thresholdCelsius: value.thresholdCelsius,
      windowDays: value.windowDays,
      ...(areaName ? { areaName } : {}),
    });
  }

  protected errorFor(controlName: keyof typeof this.form.controls): string | null {
    return monitoringControlErrorMessage(this.form.controls[controlName]);
  }

  protected describedBy(
    controlName: keyof typeof this.form.controls,
    hintId?: string,
  ): string | null {
    const ids = [
      ...(hintId ? [hintId] : []),
      ...(this.errorFor(controlName) ? [ERROR_IDS[controlName]] : []),
    ];
    return ids.length > 0 ? ids.join(' ') : null;
  }

  protected load(): void {
    const generation = ++this.loadGeneration;
    this.loading.set(true);
    this.loadError.set(null);
    this.notFound.set(false);
    const areas$ = this.areasApi.list({ page: 1, limit: AREA_SELECT_LIMIT, sort: 'name' });
    const request$ = this.ruleId
      ? forkJoin({ areas: areas$, rule: this.monitoringApi.getRule(this.ruleId) })
      : forkJoin({ areas: areas$, rule: of<MonitoringRule | null>(null) });
    request$.pipe(takeUntilDestroyed(this.destroyRef)).subscribe({
      next: ({ areas, rule }) => {
        if (generation !== this.loadGeneration) {
          return;
        }
        this.areas.set(areas.items);
        this.areasTotal.set(areas.pagination.total);
        this.existingRule.set(rule);
        if (!rule) {
          const linkedAreaId = this.selectedAreaId();
          if (
            linkedAreaId &&
            areas.pagination.total <= AREA_SELECT_LIMIT &&
            !areas.items.some((area) => area.id === linkedAreaId)
          ) {
            // The full list is known and the linked area is not in it:
            // clear the bogus selection instead of offering a phantom.
            this.form.controls.areaId.setValue('');
            this.selectedAreaId.set(null);
            this.formError.set('The linked area was not found. Choose one of your areas.');
          }
        }
        if (rule) {
          this.form.patchValue({
            name: rule.name,
            areaId: rule.areaId,
            metric: rule.metric,
            operator: rule.operator,
            thresholdCelsius: rule.thresholdCelsius,
            windowDays: rule.windowDays,
            dataMode: rule.dataMode,
            resolutionMeters: rule.resolutionMeters,
            cooldownMinutes: rule.cooldownMinutes,
            isActive: rule.isActive,
          });
          this.selectedAreaId.set(rule.areaId);
        }
        this.loading.set(false);
      },
      error: (error: unknown) => {
        if (generation !== this.loadGeneration) {
          return;
        }
        this.notFound.set(httpStatus(error) === 404);
        this.loadError.set(
          apiErrorMessage(
            error,
            this.ruleId ? 'Could not load this monitoring rule.' : 'Could not load your areas.',
          ),
        );
        this.loading.set(false);
      },
    });
  }

  protected submit(): void {
    if (this.saving()) {
      return;
    }
    this.formError.set(null);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const payload: MonitoringRuleWrite = {
      name: value.name.trim(),
      areaId: value.areaId,
      metric: value.metric,
      operator: value.operator,
      // Validators guarantee numbers are present and in range here.
      thresholdCelsius: value.thresholdCelsius as number,
      windowDays: value.windowDays as number,
      dataMode: value.dataMode,
      resolutionMeters: value.resolutionMeters as number,
      cooldownMinutes: value.cooldownMinutes as number,
      isActive: value.isActive,
    };
    // Capture the target rule now: if the route changes mid-save, this
    // completion belongs to the old rule and must be ignored.
    const savingRuleId = this.ruleId;
    this.saveSucceeded = false;
    this.saving.set(true);
    // Lock the form while saving so the payload cannot drift from what
    // is on screen. emitEvent false keeps valueChanges quiet, and the
    // form is re-enabled before server errors are applied, so enabling
    // (which reruns validators) cannot wipe those errors.
    this.form.disable({ emitEvent: false });
    const request$ = savingRuleId
      ? this.monitoringApi.updateRule(savingRuleId, payload)
      : this.monitoringApi.createRule(payload);
    this.saveSubscription = request$
      .pipe(
        finalize(() => {
          if (savingRuleId === this.ruleId) {
            this.saving.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: () => {
          if (savingRuleId !== this.ruleId) {
            return;
          }
          this.saveSucceeded = true;
          this.form.markAsPristine();
          void this.router.navigate(['/monitoring'], {
            queryParams: { notice: savingRuleId ? 'rule-updated' : 'rule-created' },
          });
        },
        error: (error: unknown) => {
          if (savingRuleId !== this.ruleId) {
            return;
          }
          this.form.enable({ emitEvent: false });
          const unmapped = applyMonitoringServerErrors(this.form, error);
          this.formError.set(
            unmapped.length > 0
              ? unmapped.join(' ')
              : apiErrorMessage(error, 'Could not save the monitoring rule. Try again.'),
          );
        },
      });
  }

  private clearServerErrorOnEdit(): void {
    const controls: AbstractControl[] = Object.values(this.form.controls);
    for (const control of controls) {
      let previous: unknown = control.value;
      control.valueChanges.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((value) => {
        // Disabling and re-enabling the form around a save re-emits the
        // same value; only a real edit clears the server error.
        const changed = !Object.is(value, previous);
        previous = value;
        if (changed && control.errors && typeof control.errors['server'] === 'string') {
          const { server: _server, ...rest } = control.errors;
          control.setErrors(Object.keys(rest).length > 0 ? rest : null);
        }
      });
    }
  }
}
