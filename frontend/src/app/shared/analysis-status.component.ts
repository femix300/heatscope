import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import type { AnalysisStatus, DataMode } from '../api/generated/types.gen';
import { dataModeLabel, statusLabel } from './format';

@Component({
  selector: 'app-analysis-status',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<span class="status" [class]="'status status-' + status()">{{ label() }}</span>`,
  styles: `
    .status {
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      border: 1px solid var(--border-strong);
      border-radius: 999px;
      padding: 0.2rem 0.65rem;
      font-family: var(--font-mono);
      font-size: 0.72rem;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    .status::before {
      content: '';
      width: 0.45rem;
      height: 0.45rem;
      border-radius: 50%;
      background: currentColor;
    }
    .status-queued {
      background: var(--surface-muted);
      color: var(--muted);
    }
    .status-running {
      border-color: rgb(245 158 11 / 50%);
      background: rgb(245 158 11 / 12%);
      color: #fbbf24;
    }
    .status-succeeded {
      border-color: rgb(232 255 71 / 45%);
      background: rgb(232 255 71 / 10%);
      color: var(--accent);
    }
    .status-failed {
      border-color: rgb(239 68 68 / 50%);
      background: rgb(239 68 68 / 12%);
      color: var(--danger-text);
    }
  `,
})
export class AnalysisStatusComponent {
  readonly status = input.required<AnalysisStatus>();
  protected readonly label = computed(() => statusLabel(this.status()));
}

@Component({
  selector: 'app-data-mode-label',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: ` <span class="mode" [class.mode-synthetic]="mode() !== 'real'">{{ label() }}</span> `,
  styles: `
    .mode {
      display: inline-flex;
      border: 1px solid var(--border-strong);
      border-radius: 999px;
      padding: 0.2rem 0.65rem;
      color: var(--muted);
      font-family: var(--font-mono);
      font-size: 0.72rem;
      font-weight: 500;
    }
    .mode-synthetic {
      border-color: rgb(245 158 11 / 55%);
      background: rgb(245 158 11 / 10%);
      color: #fbbf24;
    }
  `,
})
export class DataModeLabelComponent {
  readonly mode = input.required<DataMode>();
  protected readonly label = computed(() => dataModeLabel(this.mode()));
}
