import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { EMPTY, Subject, catchError, finalize, switchMap } from 'rxjs';

import type { PaginationMetaModel } from '../../api/generated/types.gen';
import { apiErrorMessage, httpStatus } from '../../core/api-error';
import { AuthService } from '../../core/auth.service';
import { DataModeLabelComponent } from '../../shared/analysis-status.component';
import { formatDateTime } from '../../shared/format';
import { PaginationControlsComponent } from '../../shared/pagination-controls.component';
import {
  alertConditionSummary,
  cooldownLabel,
  evaluationSummary,
  formatCelsius,
  provenanceContainsSynthetic,
  provenanceLines,
  ruleConditionSummary,
} from './monitoring-format';
import { MonitoringApiService, UnreadAlertsState } from './monitoring-api.service';
import type {
  AlertListQuery,
  MonitoringAlert,
  MonitoringEvaluateResult,
  MonitoringRule,
  RuleListQuery,
} from './monitoring.models';

type MonitoringTab = 'rules' | 'alerts';
type AlertReadFilter = '' | 'unread' | 'read';

const PAGE_LIMIT = 20;

@Component({
  selector: 'app-monitoring',
  imports: [RouterLink, DataModeLabelComponent, PaginationControlsComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>Monitoring</h1>
          <p>
            Rules check your areas on a schedule and raise in-app alerts when a threshold condition
            is met. Real and hybrid evaluation uses the latest available lag-safe archive window,
            not live satellite data; synthetic windows end today (UTC). Synthetic and hybrid values
            are labelled wherever they appear.
          </p>
        </div>
        <a class="button" routerLink="/monitoring/new">New rule</a>
      </header>

      @if (notice(); as message) {
        <p class="alert alert-success" role="status">{{ message }}</p>
      }
      @if (actionError(); as message) {
        <p class="alert alert-error" role="alert">{{ message }}</p>
      }

      <div class="tabs" role="tablist" aria-label="Monitoring sections">
        <button
          type="button"
          role="tab"
          id="monitoring-tab-rules"
          class="tab"
          [class.tab-active]="tab() === 'rules'"
          [attr.aria-selected]="tab() === 'rules'"
          aria-controls="monitoring-panel-rules"
          (click)="selectTab('rules')"
        >
          Rules
          @if (rulesPagination(); as page) {
            <span class="tab-count">{{ page.total }}</span>
          }
        </button>
        <button
          type="button"
          role="tab"
          id="monitoring-tab-alerts"
          class="tab"
          [class.tab-active]="tab() === 'alerts'"
          [attr.aria-selected]="tab() === 'alerts'"
          aria-controls="monitoring-panel-alerts"
          (click)="selectTab('alerts')"
        >
          Alerts
          @if (unreadCount(); as count) {
            @if (count > 0) {
              <span class="tab-count tab-count-unread">{{ count }} unread</span>
            }
          }
        </button>
      </div>

      @if (tab() === 'rules') {
        <section role="tabpanel" id="monitoring-panel-rules" aria-labelledby="monitoring-tab-rules">
          <h2 id="rules-heading" class="sr-only">Monitoring rules</h2>
          @if (rulesLoading() && rules().length === 0) {
            <section class="card loading-state" aria-live="polite">
              <h2>Loading rules</h2>
              <p class="muted">Fetching your monitoring rules.</p>
              <div class="skeleton-rows" aria-hidden="true">
                <span></span><span></span><span></span>
              </div>
            </section>
          } @else if (rulesError(); as message) {
            <section class="card empty-state">
              <h2>Could not load rules</h2>
              <p class="alert alert-error" role="alert">{{ message }}</p>
              <button type="button" class="button" (click)="loadRules()">Try again</button>
            </section>
          } @else if (rules().length === 0) {
            <section class="card empty-state">
              @if (rulesPagination(); as page) {
                @if (page.total > 0) {
                  <h2>No rules on this page</h2>
                  <p class="muted">This page is empty, but {{ page.total }} rules exist.</p>
                  <button type="button" class="button" (click)="onRulesPageChange(1)">
                    Go to the first page
                  </button>
                } @else {
                  <h2>No monitoring rules yet</h2>
                  <p class="muted">
                    Create a rule to be alerted when an area crosses a temperature threshold in the
                    latest lag-safe window.
                  </p>
                  <a class="button" routerLink="/monitoring/new">Create rule</a>
                }
              }
            </section>
          } @else {
            <div class="rule-list">
              @for (rule of rules(); track rule.id) {
                <article class="card rule-card">
                  <div class="rule-header">
                    <div>
                      <h3>{{ rule.name }}</h3>
                      <p class="condition">{{ ruleConditionSummary(rule) }}.</p>
                      <div class="labels">
                        <span
                          class="status-pill"
                          [class.status-active]="rule.isActive"
                          [class.status-paused]="!rule.isActive"
                        >
                          {{ rule.isActive ? 'Active' : 'Paused' }}
                        </span>
                        <app-data-mode-label [mode]="rule.dataMode" />
                        <span class="muted label-text">
                          {{ rule.resolutionMeters }} m grid ·
                          {{ cooldownLabel(rule.cooldownMinutes) }}
                        </span>
                      </div>
                    </div>
                  </div>

                  <dl class="rule-facts">
                    <div>
                      <dt>Last evaluated</dt>
                      <dd>
                        @if (rule.lastEvaluatedAt) {
                          {{ formatDateTime(rule.lastEvaluatedAt) }} UTC
                        } @else {
                          Not evaluated yet
                        }
                      </dd>
                    </div>
                    <div>
                      <dt>Last observed</dt>
                      <dd>
                        @if (rule.lastObservedValueCelsius !== null) {
                          {{ formatCelsius(rule.lastObservedValueCelsius) }}
                          @if (rule.dataMode !== 'real') {
                            <span class="synthetic-label">Contains synthetic data</span>
                          }
                          @if (rule.lastConditionMet !== null) {
                            · condition {{ rule.lastConditionMet ? 'met' : 'not met' }}
                          }
                        } @else {
                          No observation yet
                        }
                      </dd>
                    </div>
                    <div>
                      <dt>Last window</dt>
                      <dd>
                        @if (rule.lastWindowStart && rule.lastWindowEnd) {
                          {{ rule.lastWindowStart }} to {{ rule.lastWindowEnd }}
                        } @else {
                          No window evaluated yet
                        }
                      </dd>
                    </div>
                    <div>
                      <dt>Last alert</dt>
                      <dd>
                        @if (rule.lastAlertAt) {
                          {{ formatDateTime(rule.lastAlertAt) }} UTC
                        } @else {
                          No alert yet
                        }
                      </dd>
                    </div>
                  </dl>

                  @if (evaluationFor(rule.id); as result) {
                    <div
                      class="alert evaluation-result"
                      [class.alert-success]="result.evaluation.alertCreated"
                      [class.alert-warning]="!result.evaluation.alertCreated"
                      role="status"
                    >
                      <p class="evaluation-summary">
                        {{ evaluationSummary(result.evaluation) }}
                        @if (
                          result.evaluation.provenance &&
                          provenanceContainsSynthetic(result.evaluation.provenance)
                        ) {
                          <span class="synthetic-label">Contains synthetic data</span>
                        } @else if (rule.dataMode !== 'real') {
                          <span class="synthetic-label">Contains synthetic data</span>
                        }
                        @if (result.evaluation.alertCreated) {
                          <button type="button" class="link-button" (click)="selectTab('alerts')">
                            View alerts
                          </button>
                        }
                      </p>
                      @if (provenanceLines(result.evaluation.provenance).length > 0) {
                        <dl class="provenance">
                          @for (
                            line of provenanceLines(result.evaluation.provenance);
                            track line.label
                          ) {
                            <div>
                              <dt>{{ line.label }}</dt>
                              <dd>{{ line.value }}</dd>
                            </div>
                          }
                        </dl>
                      }
                    </div>
                  }

                  @if (confirmDeleteId() === rule.id) {
                    <div
                      class="confirm-delete"
                      role="group"
                      [attr.aria-label]="'Confirm deleting ' + rule.name"
                    >
                      <span> Delete this rule and all of its alerts? This cannot be undone. </span>
                      <button
                        type="button"
                        class="button button-danger"
                        [disabled]="busyRuleId() !== null"
                        (click)="deleteRule(rule)"
                      >
                        {{ busyRuleId() === rule.id ? 'Deleting...' : 'Delete' }}
                      </button>
                      <button
                        type="button"
                        class="button button-secondary"
                        [disabled]="busyRuleId() !== null"
                        (click)="confirmDeleteId.set(null)"
                      >
                        Keep
                      </button>
                    </div>
                  } @else {
                    <div class="row-actions">
                      <button
                        type="button"
                        class="button"
                        [disabled]="busyRuleId() !== null || !rule.isActive"
                        [attr.aria-label]="'Evaluate ' + rule.name + ' now'"
                        [attr.aria-describedby]="
                          rule.isActive ? null : 'evaluate-paused-hint-' + rule.id
                        "
                        (click)="evaluateRule(rule)"
                      >
                        {{ evaluatingId() === rule.id ? 'Evaluating...' : 'Evaluate now' }}
                      </button>
                      <button
                        type="button"
                        class="button button-secondary"
                        [disabled]="busyRuleId() !== null"
                        [attr.aria-label]="(rule.isActive ? 'Pause ' : 'Activate ') + rule.name"
                        (click)="toggleRule(rule)"
                      >
                        {{ rule.isActive ? 'Pause' : 'Activate' }}
                      </button>
                      <a
                        class="button button-secondary"
                        [routerLink]="['/monitoring', rule.id, 'edit']"
                        [attr.aria-label]="'Edit ' + rule.name"
                      >
                        Edit
                      </a>
                      <button
                        type="button"
                        class="button button-secondary danger-text"
                        [disabled]="busyRuleId() !== null"
                        [attr.aria-label]="'Delete ' + rule.name"
                        (click)="confirmDeleteId.set(rule.id)"
                      >
                        Delete
                      </button>
                      @if (!rule.isActive) {
                        <span class="muted label-text" [id]="'evaluate-paused-hint-' + rule.id">
                          Paused rules are not evaluated. Activate this rule to evaluate it now.
                        </span>
                      }
                    </div>
                  }
                </article>
              }
            </div>
            @if (rulesPagination(); as page) {
              <app-pagination-controls
                [pagination]="page"
                (pageChange)="onRulesPageChange($event)"
              />
            }
          }
        </section>
      } @else {
        <section
          role="tabpanel"
          id="monitoring-panel-alerts"
          aria-labelledby="monitoring-tab-alerts"
        >
          <h2 id="alerts-heading" class="sr-only">Alerts</h2>
          <form class="toolbar" aria-label="Filter alerts" (submit)="$event.preventDefault()">
            <div class="field">
              <label for="alert-read-filter">Show</label>
              <select
                id="alert-read-filter"
                [value]="alertReadFilter()"
                (change)="onAlertReadFilterChange($event)"
              >
                <option value="">All alerts</option>
                <option value="unread">Unread only</option>
                <option value="read">Read only</option>
              </select>
            </div>
            <button
              type="button"
              class="button button-secondary mark-all"
              [disabled]="!canMarkAllRead()"
              (click)="markAllRead()"
            >
              {{ markingAllRead() ? 'Marking...' : 'Mark all read' }}
            </button>
          </form>

          @if (alertsLoading() && alerts().length === 0) {
            <section class="card loading-state" aria-live="polite">
              <h2>Loading alerts</h2>
              <p class="muted">Fetching your alerts.</p>
              <div class="skeleton-rows" aria-hidden="true">
                <span></span><span></span><span></span>
              </div>
            </section>
          } @else if (alertsError(); as message) {
            <section class="card empty-state">
              <h2>Could not load alerts</h2>
              <p class="alert alert-error" role="alert">{{ message }}</p>
              <button type="button" class="button" (click)="loadAlerts()">Try again</button>
            </section>
          } @else if (alerts().length === 0) {
            <section class="card empty-state">
              @if (alertsPagination(); as page) {
                @if (page.total > 0) {
                  <h2>No alerts on this page</h2>
                  <p class="muted">This page is empty, but {{ page.total }} alerts match.</p>
                  <button type="button" class="button" (click)="onAlertsPageChange(1)">
                    Go to the first page
                  </button>
                } @else if (alertReadFilter() === 'unread') {
                  <h2>No unread alerts</h2>
                  <p class="muted">You are all caught up.</p>
                } @else if (alertReadFilter() === 'read') {
                  <h2>No read alerts</h2>
                  <p class="muted">Alerts you mark read will appear here.</p>
                } @else {
                  <h2>No alerts yet</h2>
                  <p class="muted">
                    When a rule condition is met in the latest lag-safe window, its alert appears
                    here.
                  </p>
                  <button type="button" class="button" (click)="selectTab('rules')">
                    View rules
                  </button>
                }
              }
            </section>
          } @else {
            <div class="alert-list">
              @for (alert of alerts(); track alert.id) {
                <article class="card alert-card" [class.alert-unread]="!alert.isRead">
                  <div class="alert-header">
                    <div>
                      <h3>{{ alert.ruleName }}</h3>
                      <p class="condition">{{ alert.message }}</p>
                      <p class="muted alert-meta">
                        {{ alertConditionSummary(alert) }} · window {{ alert.windowStart }} to
                        {{ alert.windowEnd }} · {{ formatDateTime(alert.createdAt) }} UTC
                      </p>
                      <div class="labels">
                        <span
                          class="status-pill"
                          [class.status-active]="!alert.isRead"
                          [class.status-paused]="alert.isRead"
                        >
                          {{ alert.isRead ? 'Read' : 'Unread' }}
                        </span>
                        <app-data-mode-label [mode]="alert.dataMode" />
                        @if (alert.containsSynthetic) {
                          <span class="synthetic-label">Contains synthetic data</span>
                        }
                      </div>
                    </div>
                    <div class="observed">
                      <span class="observed-value">{{
                        formatCelsius(alert.observedValueCelsius)
                      }}</span>
                      @if (alert.containsSynthetic) {
                        <span class="synthetic-label">Contains synthetic data</span>
                      }
                      <span class="muted"
                        >observed vs {{ formatCelsius(alert.thresholdCelsius) }} threshold</span
                      >
                    </div>
                  </div>
                  @if (provenanceLines(alert.provenance).length > 0) {
                    <dl class="provenance">
                      @for (line of provenanceLines(alert.provenance); track line.label) {
                        <div>
                          <dt>{{ line.label }}</dt>
                          <dd>{{ line.value }}</dd>
                        </div>
                      }
                    </dl>
                  }
                  @if (!alert.isRead) {
                    <div class="row-actions">
                      <button
                        type="button"
                        class="button button-secondary"
                        [disabled]="markingReadId() !== null || markingAllRead()"
                        [attr.aria-label]="'Mark alert from ' + alert.ruleName + ' as read'"
                        (click)="markRead(alert)"
                      >
                        {{ markingReadId() === alert.id ? 'Marking...' : 'Mark read' }}
                      </button>
                    </div>
                  }
                </article>
              }
            </div>
            @if (alertsPagination(); as page) {
              <app-pagination-controls
                [pagination]="page"
                (pageChange)="onAlertsPageChange($event)"
              />
            }
          }
        </section>
      }
    </main>
  `,
  styles: `
    .tabs {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }
    .tab {
      display: inline-flex;
      align-items: center;
      gap: 0.5rem;
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.55rem 1rem;
      background: var(--surface);
      color: var(--ink);
      font-weight: 700;
      cursor: pointer;
    }
    .tab-active {
      border-color: var(--teal);
      background: var(--teal);
      color: #fff;
    }
    .tab-count {
      border-radius: 999px;
      padding: 0.1rem 0.5rem;
      background: rgb(16 42 67 / 10%);
      font-size: 0.8rem;
    }
    .tab-active .tab-count {
      background: rgb(255 255 255 / 22%);
    }
    .tab-count-unread {
      background: #fef3c7;
      color: #92400e;
    }
    .rule-list,
    .alert-list {
      display: grid;
      gap: 1rem;
    }
    .rule-card,
    .alert-card {
      padding: 1.2rem;
    }
    .alert-unread {
      border-left: 5px solid var(--amber);
    }
    .rule-header,
    .alert-header {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 1rem;
    }
    .rule-header h3,
    .alert-header h3 {
      margin: 0 0 0.3rem;
      font-size: 1.1rem;
    }
    .condition {
      margin: 0;
      line-height: 1.5;
    }
    .labels {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.45rem;
      margin-top: 0.6rem;
    }
    .status-pill,
    .synthetic-label {
      display: inline-flex;
      border-radius: 999px;
      padding: 0.2rem 0.6rem;
      font-size: 0.78rem;
      font-weight: 700;
    }
    .status-active {
      background: #dcfce7;
      color: #166534;
    }
    .status-paused {
      background: #e8edf5;
      color: #334155;
    }
    .synthetic-label {
      border: 1px solid #f59e0b;
      background: #fffbeb;
      color: #92400e;
    }
    .label-text {
      font-size: 0.85rem;
    }
    .rule-facts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(12rem, 100%), 1fr));
      gap: 1rem;
      margin: 1rem 0;
    }
    .rule-facts dt {
      color: var(--muted);
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
    }
    .rule-facts dd {
      margin: 0.25rem 0 0;
    }
    .row-actions,
    .confirm-delete {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
      margin-top: 1rem;
    }
    .row-actions .button,
    .confirm-delete .button {
      min-height: 2.35rem;
      padding: 0.4rem 0.8rem;
      font-size: 0.9rem;
    }
    .danger-text {
      color: var(--danger);
    }
    .link-button {
      border: 0;
      padding: 0;
      background: transparent;
      color: var(--teal-dark);
      font: inherit;
      font-weight: 700;
      text-decoration: underline;
      cursor: pointer;
    }
    .alert-meta {
      margin: 0.35rem 0 0;
      font-size: 0.88rem;
      line-height: 1.5;
    }
    .observed {
      display: grid;
      gap: 0.15rem;
      text-align: right;
    }
    .observed-value {
      font-size: 1.6rem;
      font-weight: 750;
      letter-spacing: -0.03em;
    }
    .mark-all {
      margin-bottom: 0;
    }
    .evaluation-summary {
      margin: 0;
    }
    .provenance {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(14rem, 100%), 1fr));
      gap: 0.6rem 1rem;
      margin: 0.8rem 0 0;
      font-size: 0.88rem;
    }
    .provenance dt {
      color: var(--muted);
      font-size: 0.75rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
    }
    .provenance dd {
      margin: 0.15rem 0 0;
      overflow-wrap: anywhere;
    }
    .observed .synthetic-label {
      justify-self: end;
    }
    @media (max-width: 720px) {
      .alert-header {
        flex-direction: column;
      }
      .observed {
        text-align: left;
      }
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

    .tabs {
      gap: 0.6rem;
      margin-bottom: 1.5rem;
    }
    .tab {
      border-color: var(--hs-border);
      background: transparent;
      color: var(--hs-muted);
      transition:
        border-color 150ms ease,
        color 150ms ease,
        background-color 150ms ease;
    }
    .tab:hover {
      border-color: var(--hs-accent);
      color: var(--hs-text);
    }
    .tab-active {
      border-color: var(--hs-accent);
      background: var(--hs-accent);
      color: #0a0a0a;
    }
    .tab-count {
      background: rgb(255 255 255 / 10%);
      font-family: var(--hs-mono);
    }
    .tab-active .tab-count {
      background: rgb(10 10 10 / 16%);
    }
    .tab-count-unread {
      background: rgb(245 158 11 / 22%);
      color: #fcd34d;
    }
    .tab-active .tab-count-unread {
      background: rgb(10 10 10 / 16%);
      color: #0a0a0a;
    }
    .rule-list,
    .alert-list {
      gap: 1.1rem;
    }
    .rule-card,
    .alert-card {
      padding: clamp(1.2rem, 3vw, 1.6rem);
      animation: hs-slide-in 220ms ease-out both;
    }
    .alert-card:nth-child(2) {
      animation-delay: 40ms;
    }
    .alert-card:nth-child(3) {
      animation-delay: 80ms;
    }
    .alert-card:nth-child(n + 4) {
      animation-delay: 120ms;
    }
    .alert-unread {
      border-left: 3px solid #f59e0b;
    }
    .rule-header h3,
    .alert-header h3 {
      font-size: 1.25rem;
    }
    .condition {
      color: var(--hs-muted);
    }
    .status-pill,
    .synthetic-label {
      font-family: var(--hs-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.04em;
    }
    .status-active {
      background: rgb(232 255 71 / 14%);
      color: var(--hs-accent);
    }
    .status-paused {
      background: rgb(255 255 255 / 8%);
      color: var(--hs-muted);
    }
    .synthetic-label {
      border-color: rgb(245 158 11 / 60%);
      background: rgb(245 158 11 / 12%);
      color: #fcd34d;
    }
    .rule-facts dt,
    .provenance dt {
      color: var(--hs-muted);
      font-family: var(--hs-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.08em;
    }
    .rule-facts dd,
    .provenance dd {
      font-family: var(--hs-mono);
      font-size: 0.9rem;
      line-height: 1.55;
    }
    .link-button {
      color: var(--hs-accent);
    }
    .observed-value {
      font-family: var(--hs-display);
      font-size: 2rem;
    }
    .alert-meta {
      font-family: var(--hs-mono);
      font-size: 0.8rem;
    }
  `,
})
export class MonitoringComponent implements OnInit {
  private readonly api = inject(MonitoringApiService);
  private readonly unreadState = inject(UnreadAlertsState);
  private readonly auth = inject(AuthService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);
  private readonly ruleQueries = new Subject<RuleListQuery>();
  private readonly alertQueries = new Subject<AlertListQuery>();

  protected readonly tab = signal<MonitoringTab>(
    this.route.snapshot.queryParamMap.get('tab') === 'alerts' ? 'alerts' : 'rules',
  );
  protected readonly notice = signal<string | null>(noticeFromQuery(this.route));
  protected readonly actionError = signal<string | null>(null);
  protected readonly unreadCount = this.unreadState.count;

  protected readonly rules = signal<MonitoringRule[]>([]);
  protected readonly rulesPagination = signal<PaginationMetaModel | null>(null);
  protected readonly rulesLoading = signal(true);
  protected readonly rulesError = signal<string | null>(null);
  protected readonly rulesPage = signal(1);
  protected readonly confirmDeleteId = signal<string | null>(null);
  protected readonly busyRuleId = signal<string | null>(null);
  protected readonly evaluatingId = signal<string | null>(null);
  private readonly evaluations = signal<ReadonlyMap<string, MonitoringEvaluateResult>>(new Map());

  protected readonly alerts = signal<MonitoringAlert[]>([]);
  protected readonly alertsPagination = signal<PaginationMetaModel | null>(null);
  protected readonly alertsLoading = signal(true);
  protected readonly alertsError = signal<string | null>(null);
  protected readonly alertsPage = signal(1);
  protected readonly alertReadFilter = signal<AlertReadFilter>('');
  protected readonly markingReadId = signal<string | null>(null);
  protected readonly markingAllRead = signal(false);

  protected readonly ruleConditionSummary = ruleConditionSummary;
  protected readonly alertConditionSummary = alertConditionSummary;
  protected readonly cooldownLabel = cooldownLabel;
  protected readonly evaluationSummary = evaluationSummary;
  protected readonly formatCelsius = formatCelsius;
  protected readonly formatDateTime = formatDateTime;
  protected readonly provenanceLines = provenanceLines;
  protected readonly provenanceContainsSynthetic = provenanceContainsSynthetic;
  protected readonly hasUnread = computed(() => (this.unreadCount() ?? 0) > 0);
  // A stale zero badge must not disable mark-all while unread alerts are
  // on screen; an unknown count leaves it enabled rather than guessing.
  protected readonly canMarkAllRead = computed(
    () =>
      !this.markingAllRead() &&
      this.markingReadId() === null &&
      (this.alerts().some((alert) => !alert.isRead) || this.unreadCount() !== 0),
  );

  constructor() {
    // Identity change (for example a cross-tab login as someone else)
    // resets every list and banner so the previous user's rules and
    // alerts are never shown to, or mutated by, the new user.
    let lastUserId: string | null | undefined;
    effect(() => {
      const userId = this.auth.user()?.id ?? null;
      if (lastUserId === undefined) {
        lastUserId = userId;
        return;
      }
      if (userId === lastUserId) {
        return;
      }
      lastUserId = userId;
      this.resetForIdentityChange();
      if (userId !== null) {
        this.loadRules();
        this.loadAlerts();
        this.unreadState.refresh();
      }
    });
  }

  private currentUserId(): string | null {
    return this.auth.user()?.id ?? null;
  }

  private resetForIdentityChange(): void {
    this.rules.set([]);
    this.rulesPagination.set(null);
    this.rulesError.set(null);
    this.rulesPage.set(1);
    this.alerts.set([]);
    this.alertsPagination.set(null);
    this.alertsError.set(null);
    this.alertsPage.set(1);
    this.alertReadFilter.set('');
    this.evaluations.set(new Map());
    this.notice.set(null);
    this.actionError.set(null);
    this.confirmDeleteId.set(null);
    this.busyRuleId.set(null);
    this.evaluatingId.set(null);
    this.markingReadId.set(null);
    this.markingAllRead.set(false);
    this.unreadState.clear();
  }

  ngOnInit(): void {
    this.ruleQueries
      .pipe(
        switchMap((query) =>
          this.api.listRules(query).pipe(
            catchError((error: unknown) => {
              this.rulesError.set(apiErrorMessage(error, 'Could not load monitoring rules.'));
              this.rulesLoading.set(false);
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((result) => {
        if (
          result.items.length === 0 &&
          result.pagination.total > 0 &&
          result.pagination.page > 1
        ) {
          const target = Math.min(
            result.pagination.page - 1,
            Math.max(1, result.pagination.totalPages),
          );
          if (target !== this.rulesPage()) {
            this.rulesPage.set(target);
            this.loadRules();
            return;
          }
        }
        this.rules.set(result.items);
        this.rulesPagination.set(result.pagination);
        this.rulesLoading.set(false);
      });

    this.alertQueries
      .pipe(
        switchMap((query) =>
          this.api.listAlerts(query).pipe(
            catchError((error: unknown) => {
              this.alertsError.set(apiErrorMessage(error, 'Could not load alerts.'));
              this.alertsLoading.set(false);
              return EMPTY;
            }),
          ),
        ),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((result) => {
        if (
          result.items.length === 0 &&
          result.pagination.total > 0 &&
          result.pagination.page > 1
        ) {
          const target = Math.min(
            result.pagination.page - 1,
            Math.max(1, result.pagination.totalPages),
          );
          if (target !== this.alertsPage()) {
            this.alertsPage.set(target);
            this.loadAlerts();
            return;
          }
        }
        this.alerts.set(result.items);
        this.alertsPagination.set(result.pagination);
        this.alertsLoading.set(false);
      });

    // Keep the tab in the URL so refresh and back/forward preserve it.
    this.route.queryParamMap.pipe(takeUntilDestroyed(this.destroyRef)).subscribe((params) => {
      const tab: MonitoringTab = params.get('tab') === 'alerts' ? 'alerts' : 'rules';
      if (tab !== this.tab()) {
        this.tab.set(tab);
        if (tab === 'alerts') {
          this.loadAlerts();
          this.unreadState.refresh();
        }
      }
    });

    this.loadRules();
    this.loadAlerts();
    this.unreadState.refresh();
  }

  protected selectTab(tab: MonitoringTab): void {
    this.tab.set(tab);
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: { tab: tab === 'alerts' ? 'alerts' : null },
      queryParamsHandling: 'merge',
    });
    if (tab === 'alerts') {
      this.loadAlerts();
      this.unreadState.refresh();
    }
  }

  protected evaluationFor(ruleId: string): MonitoringEvaluateResult | null {
    return this.evaluations().get(ruleId) ?? null;
  }

  protected loadRules(): void {
    // Evaluation banners describe the list as it was; a reload or page
    // change starts clean rather than showing stale results.
    this.evaluations.set(new Map());
    this.rulesLoading.set(true);
    this.rulesError.set(null);
    this.ruleQueries.next({ page: this.rulesPage(), limit: PAGE_LIMIT, sort: '-createdAt' });
  }

  protected loadAlerts(): void {
    this.alertsLoading.set(true);
    this.alertsError.set(null);
    const filter = this.alertReadFilter();
    this.alertQueries.next({
      page: this.alertsPage(),
      limit: PAGE_LIMIT,
      sort: '-createdAt',
      ...(filter === 'unread' ? { read: false } : filter === 'read' ? { read: true } : {}),
    });
  }

  protected onRulesPageChange(page: number): void {
    this.rulesPage.set(page);
    this.confirmDeleteId.set(null);
    this.loadRules();
  }

  protected onAlertsPageChange(page: number): void {
    this.alertsPage.set(page);
    this.loadAlerts();
  }

  protected onAlertReadFilterChange(event: Event): void {
    this.alertReadFilter.set((event.target as HTMLSelectElement).value as AlertReadFilter);
    this.alertsPage.set(1);
    this.loadAlerts();
  }

  protected toggleRule(rule: MonitoringRule): void {
    if (this.busyRuleId()) {
      return;
    }
    const userId = this.currentUserId();
    this.busyRuleId.set(rule.id);
    this.actionError.set(null);
    this.api
      .updateRule(rule.id, { isActive: !rule.isActive })
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.busyRuleId.set(null);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (updated) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.replaceRule(updated);
          this.notice.set(
            updated.isActive ? `"${updated.name}" is active.` : `"${updated.name}" is paused.`,
          );
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          if (httpStatus(error) === 404) {
            this.notice.set(`"${rule.name}" no longer exists, so the list has been refreshed.`);
            this.loadRules();
          } else {
            this.actionError.set(
              apiErrorMessage(error, `Could not update "${rule.name}". Try again.`),
            );
          }
        },
      });
  }

  protected deleteRule(rule: MonitoringRule): void {
    if (this.busyRuleId()) {
      return;
    }
    const userId = this.currentUserId();
    this.busyRuleId.set(rule.id);
    this.actionError.set(null);
    this.api
      .deleteRule(rule.id)
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.busyRuleId.set(null);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (message) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.confirmDeleteId.set(null);
          this.notice.set(message);
          this.refreshAfterRuleRemoval();
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.confirmDeleteId.set(null);
          if (httpStatus(error) === 404) {
            this.notice.set(`"${rule.name}" was already deleted, so the list has been refreshed.`);
            this.refreshAfterRuleRemoval();
          } else {
            this.actionError.set(
              apiErrorMessage(error, `Could not delete "${rule.name}". Try again.`),
            );
          }
        },
      });
  }

  protected evaluateRule(rule: MonitoringRule): void {
    if (this.busyRuleId() || !rule.isActive) {
      return;
    }
    const userId = this.currentUserId();
    this.busyRuleId.set(rule.id);
    this.evaluatingId.set(rule.id);
    this.actionError.set(null);
    this.api
      .evaluateRule(rule.id)
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.busyRuleId.set(null);
            this.evaluatingId.set(null);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (result) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.replaceRule(result.rule);
          this.evaluations.update((current) => new Map(current).set(rule.id, result));
          this.alertsPage.set(1);
          this.loadAlerts();
          this.unreadState.refresh();
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          if (httpStatus(error) === 404) {
            this.notice.set(`"${rule.name}" no longer exists, so the list has been refreshed.`);
            this.loadRules();
            this.loadAlerts();
            this.unreadState.refresh();
          } else {
            this.actionError.set(
              apiErrorMessage(error, `Could not evaluate "${rule.name}". Try again.`),
            );
          }
        },
      });
  }

  protected markRead(alert: MonitoringAlert): void {
    if (this.markingReadId() || this.markingAllRead()) {
      return;
    }
    const userId = this.currentUserId();
    this.markingReadId.set(alert.id);
    this.actionError.set(null);
    this.api
      .markAlertRead(alert.id)
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.markingReadId.set(null);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (updated) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.alerts.update((alerts) =>
            alerts.map((item) => (item.id === updated.id ? updated : item)),
          );
          if (this.unreadCount() !== null) {
            this.unreadState.set((this.unreadCount() ?? 1) - 1);
          }
          this.unreadState.refresh();
          if (this.alertReadFilter() === 'unread') {
            this.loadAlerts();
          }
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          if (httpStatus(error) === 404) {
            this.notice.set('That alert no longer exists, so the list has been refreshed.');
            this.loadAlerts();
            this.unreadState.refresh();
          } else {
            this.actionError.set(apiErrorMessage(error, 'Could not mark the alert read.'));
          }
        },
      });
  }

  protected markAllRead(): void {
    if (this.markingAllRead() || this.markingReadId()) {
      return;
    }
    const userId = this.currentUserId();
    this.markingAllRead.set(true);
    this.actionError.set(null);
    this.api
      .markAllAlertsRead()
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.markingAllRead.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: ({ updatedCount }) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.alerts.update((alerts) =>
            alerts.map((alert) => ({
              ...alert,
              isRead: true,
              readAt: alert.readAt ?? new Date().toISOString(),
            })),
          );
          this.unreadState.set(0);
          this.notice.set(
            updatedCount === 1 ? '1 alert marked read.' : `${updatedCount} alerts marked read.`,
          );
          this.loadAlerts();
          this.unreadState.refresh();
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.actionError.set(apiErrorMessage(error, 'Could not mark all alerts read.'));
        },
      });
  }

  private replaceRule(updated: MonitoringRule): void {
    this.rules.update((rules) => rules.map((rule) => (rule.id === updated.id ? updated : rule)));
  }

  // Deleting a rule deletes its alerts too, so the alerts list and the
  // unread badge refresh alongside the rules list.
  private refreshAfterRuleRemoval(): void {
    if (this.rules().length <= 1 && this.rulesPage() > 1) {
      this.rulesPage.update((page) => page - 1);
    }
    this.loadRules();
    this.loadAlerts();
    this.unreadState.refresh();
  }
}

function noticeFromQuery(route: ActivatedRoute): string | null {
  switch (route.snapshot.queryParamMap.get('notice')) {
    case 'rule-created':
      return 'Monitoring rule created.';
    case 'rule-updated':
      return 'Monitoring rule updated.';
    default:
      return null;
  }
}
