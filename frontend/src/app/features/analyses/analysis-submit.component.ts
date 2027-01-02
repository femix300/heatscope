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
import { finalize } from 'rxjs';

import type { AnalysisCreate, AreaResponse, DataMode } from '../../api/generated/types.gen';
import { apiErrorMessage } from '../../core/api-error';
import { AnalysesApiService } from '../../core/api/analyses-api.service';
import { AreasApiService } from '../../core/api/areas-api.service';
import {
  MAX_NAME_LENGTH,
  MAX_RANGE_DAYS,
  MAX_RESOLUTION_METERS,
  MIN_RESOLUTION_METERS,
  applyAnalysisServerErrors,
  controlErrorMessage,
  dateRangeErrorMessage,
  dateRangeValidator,
  defaultDateRange,
  integerResolutionValidator,
  trimmedNameValidator,
} from './analysis-submit-form';
import { IdempotencyKeyTracker } from './idempotency-key';

const AREA_SELECT_LIMIT = 100;

interface DataModeOption {
  value: DataMode;
  label: string;
  explanation: string;
}

@Component({
  selector: 'app-analysis-submit',
  imports: [ReactiveFormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>New analysis</h1>
          <p>
            Run a heat analysis over one of your areas. The analysis runs in the background; you
            will be taken to its page to follow progress.
          </p>
        </div>
        @if (submitting()) {
          <span class="button button-secondary disabled-link" aria-disabled="true"
            >All analyses</span
          >
        } @else {
          <a class="button button-secondary" routerLink="/analyses">All analyses</a>
        }
      </header>

      @if (areasLoading()) {
        <section class="card loading-state" aria-live="polite">
          <h2>Loading your areas</h2>
          <p class="muted">Fetching the areas you can analyse.</p>
          <div class="skeleton-rows" aria-hidden="true">
            <span></span><span></span><span></span>
          </div>
        </section>
      } @else if (areasError(); as message) {
        <section class="card empty-state">
          <h2>Could not load your areas</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <button type="button" class="button" (click)="loadAreas()">Try again</button>
        </section>
      } @else if (areas().length === 0 && !preselectedAreaId) {
        <section class="card empty-state">
          <h2>Create an area first</h2>
          <p class="muted">An analysis runs over an area polygon, and you have none yet.</p>
          <a class="button" routerLink="/areas/new">Create area</a>
        </section>
      } @else {
        <form class="card form-card" [formGroup]="form" (ngSubmit)="submit()" novalidate>
          @if (formError(); as message) {
            <p class="alert alert-error" role="alert">{{ message }}</p>
          }

          <div class="field">
            <label for="analysis-name">Name</label>
            <input
              id="analysis-name"
              type="text"
              formControlName="name"
              [attr.maxlength]="maxNameLength"
              autocomplete="off"
              [attr.aria-invalid]="errorFor('name') ? 'true' : null"
              aria-describedby="name-hint"
            />
            <span class="hint" id="name-hint">Up to {{ maxNameLength }} characters.</span>
            @if (errorFor('name'); as message) {
              <span class="field-error" role="alert">{{ message }}</span>
            }
          </div>

          <div class="field">
            <label for="analysis-area">Area</label>
            <select
              id="analysis-area"
              formControlName="areaId"
              [attr.aria-invalid]="errorFor('areaId') ? 'true' : null"
            >
              <option value="">Choose an area</option>
              @for (area of areas(); track area.id) {
                <option [value]="area.id">{{ area.name }}</option>
              }
              @if (preselectedMissing()) {
                <option [value]="preselectedAreaId ?? ''">Selected area</option>
              }
            </select>
            @if (areasTruncated()) {
              <span class="hint">
                Showing the first {{ areaSelectLimit }} areas by name. Open an area from the areas
                page to analyse one that is not listed.
              </span>
            }
            <span class="hint">
              Need a different polygon?
              @if (submitting()) {
                <span aria-disabled="true">Create a new area</span>
              } @else {
                <a routerLink="/areas/new">Create a new area</a>
              }
            </span>
            @if (errorFor('areaId'); as message) {
              <span class="field-error" role="alert">{{ message }}</span>
            }
          </div>

          <div class="date-row">
            <div class="field">
              <label for="analysis-start">Start date (UTC)</label>
              <input
                id="analysis-start"
                type="date"
                formControlName="startDate"
                [attr.aria-invalid]="dateError() || errorFor('startDate') ? 'true' : null"
              />
              @if (errorFor('startDate'); as message) {
                <span class="field-error" role="alert">{{ message }}</span>
              }
            </div>
            <div class="field">
              <label for="analysis-end">End date (UTC)</label>
              <input
                id="analysis-end"
                type="date"
                formControlName="endDate"
                [attr.aria-invalid]="dateError() || errorFor('endDate') ? 'true' : null"
                aria-describedby="dates-hint"
              />
              @if (errorFor('endDate'); as message) {
                <span class="field-error" role="alert">{{ message }}</span>
              }
            </div>
          </div>
          <p class="hint">
            Inclusive range of at most {{ maxRangeDays }} days. The default ends seven days ago
            because real archive data arrives with a lag; real and hybrid analyses reject end dates
            inside that lag.
          </p>
          @if (dateError(); as message) {
            <p class="field-error" role="alert">{{ message }}</p>
          }

          <div class="field">
            <label for="analysis-resolution">Grid resolution (metres)</label>
            <input
              id="analysis-resolution"
              type="number"
              formControlName="resolutionMeters"
              [min]="minResolution"
              [max]="maxResolution"
              step="1"
              inputmode="numeric"
              [attr.aria-invalid]="errorFor('resolutionMeters') ? 'true' : null"
              aria-describedby="resolution-hint"
            />
            <span class="hint" id="resolution-hint">
              Whole number from {{ minResolution }} to {{ maxResolution }}. Smaller cells give finer
              detail and more cells.
            </span>
            @if (errorFor('resolutionMeters'); as message) {
              <span class="field-error" role="alert">{{ message }}</span>
            }
          </div>

          <fieldset class="field mode-fieldset">
            <legend>Data mode</legend>
            @for (option of dataModeOptions; track option.value) {
              <label class="mode-option">
                <input type="radio" formControlName="dataMode" [value]="option.value" />
                <span>
                  <strong>{{ option.label }}</strong>
                  <span class="hint mode-explanation">{{ option.explanation }}</span>
                </span>
              </label>
            }
            @if (errorFor('dataMode'); as message) {
              <span class="field-error" role="alert">{{ message }}</span>
            }
          </fieldset>

          <div class="form-actions">
            <button type="submit" class="button" [disabled]="submitting()">
              {{ submitting() ? 'Submitting…' : 'Submit analysis' }}
            </button>
            @if (submitting()) {
              <span class="button button-secondary disabled-link" aria-disabled="true">Cancel</span>
            } @else {
              <a class="button button-secondary" routerLink="/analyses">Cancel</a>
            }
          </div>
        </form>
      }
    </main>
  `,
  styles: `
    .form-card {
      max-width: 44rem;
      padding: 1.4rem;
    }
    .date-row {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(14rem, 100%), 1fr));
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
    .mode-option {
      display: flex;
      align-items: flex-start;
      gap: 0.6rem;
      padding: 0.55rem 0;
      font-weight: 400;
      cursor: pointer;
    }
    .mode-option input {
      margin-top: 0.25rem;
    }
    .mode-explanation {
      display: block;
      margin-top: 0.15rem;
    }
    .disabled-link {
      opacity: 0.55;
      cursor: not-allowed;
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
  `,
})
export class AnalysisSubmitComponent implements OnInit {
  private readonly areasApi = inject(AreasApiService);
  private readonly analysesApi = inject(AnalysesApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly destroyRef = inject(DestroyRef);
  private readonly idempotency = new IdempotencyKeyTracker();

  protected readonly maxNameLength = MAX_NAME_LENGTH;
  protected readonly maxRangeDays = MAX_RANGE_DAYS;
  protected readonly minResolution = MIN_RESOLUTION_METERS;
  protected readonly maxResolution = MAX_RESOLUTION_METERS;
  protected readonly areaSelectLimit = AREA_SELECT_LIMIT;
  protected readonly preselectedAreaId = this.route.snapshot.queryParamMap.get('areaId');

  protected readonly dataModeOptions: readonly DataModeOption[] = [
    {
      value: 'hybrid',
      label: 'Hybrid (recommended)',
      explanation:
        'Real archive baseline plus labelled synthetic spatial variation, so cells differ across the area. Synthetic parts are labelled in the results.',
    },
    {
      value: 'real',
      label: 'Real archive data',
      explanation:
        'Observed archive data only, at the archive grid resolution. Nearby cells may share the same source values.',
    },
    {
      value: 'synthetic',
      label: 'Synthetic data',
      explanation:
        'Fully generated values for trying the workflow. Labelled synthetic everywhere and never presented as observed.',
    },
  ];

  protected readonly areasLoading = signal(true);
  protected readonly areasError = signal<string | null>(null);
  protected readonly areas = signal<AreaResponse[]>([]);
  protected readonly areasTotal = signal(0);
  protected readonly submitting = signal(false);
  private submissionSucceeded = false;
  protected readonly formError = signal<string | null>(null);

  private readonly defaults = defaultDateRange();
  protected readonly form = new FormGroup(
    {
      name: new FormControl('', { nonNullable: true, validators: [trimmedNameValidator] }),
      areaId: new FormControl(this.preselectedAreaId ?? '', {
        nonNullable: true,
        validators: [Validators.required],
      }),
      startDate: new FormControl(this.defaults.startDate, {
        nonNullable: true,
        validators: [Validators.required],
      }),
      endDate: new FormControl(this.defaults.endDate, {
        nonNullable: true,
        validators: [Validators.required],
      }),
      resolutionMeters: new FormControl<number | null>(500, {
        validators: [integerResolutionValidator],
      }),
      dataMode: new FormControl<DataMode>('hybrid', {
        nonNullable: true,
        validators: [Validators.required],
      }),
    },
    { validators: [dateRangeValidator()] },
  );

  canLeave(): boolean {
    return !this.submitting() || this.submissionSucceeded;
  }

  ngOnInit(): void {
    this.clearServerErrorOnEdit();
    this.loadAreas();
  }

  protected areasTruncated(): boolean {
    return this.areasTotal() > AREA_SELECT_LIMIT;
  }

  protected preselectedMissing(): boolean {
    return (
      this.preselectedAreaId !== null &&
      !this.areas().some((area) => area.id === this.preselectedAreaId)
    );
  }

  protected errorFor(controlName: keyof typeof this.form.controls): string | null {
    return controlErrorMessage(this.form.controls[controlName]);
  }

  protected dateError(): string | null {
    const start = this.form.controls.startDate;
    const end = this.form.controls.endDate;
    if (!start.touched && !end.touched) {
      return null;
    }
    return dateRangeErrorMessage(this.form);
  }

  protected loadAreas(): void {
    this.areasLoading.set(true);
    this.areasError.set(null);
    this.areasApi
      .list({ page: 1, limit: AREA_SELECT_LIMIT, sort: 'name' })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (result) => {
          this.areas.set(result.items);
          this.areasTotal.set(result.pagination.total);
          this.areasLoading.set(false);
        },
        error: (error: unknown) => {
          this.areasError.set(apiErrorMessage(error, 'Could not load your areas. Try again.'));
          this.areasLoading.set(false);
        },
      });
  }

  protected submit(): void {
    if (this.submitting()) {
      return;
    }
    this.formError.set(null);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const payload: AnalysisCreate = {
      areaId: value.areaId,
      name: value.name.trim(),
      startDate: value.startDate,
      endDate: value.endDate,
      // The integer validator guarantees a whole number here.
      resolutionMeters: value.resolutionMeters as number,
      dataMode: value.dataMode,
    };
    this.submissionSucceeded = false;
    this.submitting.set(true);
    // Lock the form and in-page navigation while the request is in flight:
    // leaving now could still create the analysis while losing the
    // idempotency key a retry would need to deduplicate it.
    this.form.disable({ emitEvent: false });
    this.analysesApi
      .submit(payload, this.idempotency.keyFor(payload))
      .pipe(
        finalize(() => {
          this.submitting.set(false);
          this.form.enable({ emitEvent: false });
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (analysis) => {
          this.submissionSucceeded = true;
          this.idempotency.markSucceeded(payload);
          void this.router.navigate(['/analyses', analysis.id]);
        },
        error: (error: unknown) => {
          const unmapped = applyAnalysisServerErrors(this.form, error);
          this.formError.set(
            unmapped.length > 0
              ? unmapped.join(' ')
              : apiErrorMessage(
                  error,
                  'Could not submit the analysis. Check the form and try again.',
                ),
          );
        },
      });
  }

  private clearServerErrorOnEdit(): void {
    const controls: AbstractControl[] = Object.values(this.form.controls);
    for (const control of controls) {
      control.valueChanges.pipe(takeUntilDestroyed(this.destroyRef)).subscribe(() => {
        if (control.errors && typeof control.errors['server'] === 'string') {
          const { server: _server, ...rest } = control.errors;
          control.setErrors(Object.keys(rest).length > 0 ? rest : null);
        }
      });
    }
  }
}
