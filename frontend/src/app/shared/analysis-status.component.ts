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
      border-radius: 999px;
      padding: 0.2rem 0.6rem;
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.01em;
    }
    .status-queued {
      background: #e8edf5;
      color: #334155;
    }
    .status-running {
      background: #fef3c7;
      color: #92400e;
    }
    .status-succeeded {
      background: #dcfce7;
      color: #166534;
    }
    .status-failed {
      background: #fee2e2;
      color: #991b1b;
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
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 0.18rem 0.55rem;
      color: var(--muted);
      font-size: 0.78rem;
      font-weight: 650;
    }
    .mode-synthetic {
      border-color: #f59e0b;
      background: #fffbeb;
      color: #92400e;
    }
  `,
})
export class DataModeLabelComponent {
  readonly mode = input.required<DataMode>();
  protected readonly label = computed(() => dataModeLabel(this.mode()));
}
