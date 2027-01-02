import { ChangeDetectionStrategy, Component } from '@angular/core';

@Component({
  selector: 'app-brand',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <svg class="mark" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <circle cx="20" cy="20" r="13.5" fill="none" stroke="#f0f0f0" stroke-width="3.5" />
      <path
        d="M10.5 16.5q4.75-5 9.5 0t9.5 0"
        fill="none"
        stroke="#e8ff47"
        stroke-width="3"
        stroke-linecap="round"
      />
      <path
        d="M10.5 24q4.75-5 9.5 0t9.5 0"
        fill="none"
        stroke="#f59e0b"
        stroke-width="3"
        stroke-linecap="round"
      />
      <line
        x1="30"
        y1="30"
        x2="41"
        y2="41"
        stroke="#f0f0f0"
        stroke-width="4.5"
        stroke-linecap="round"
      />
    </svg>
    <span class="wordmark">heat<span class="scope">scope</span></span>
  `,
  styles: `
    :host {
      display: inline-flex;
      align-items: center;
      gap: 0.55rem;
    }
    .mark {
      width: 1.85rem;
      height: 1.85rem;
      flex: none;
    }
    .wordmark {
      color: var(--ink);
      font-family: var(--font-display);
      font-size: 1.3rem;
      font-weight: 700;
      letter-spacing: -0.03em;
      line-height: 1;
    }
    .scope {
      color: var(--accent);
    }
  `,
})
export class BrandComponent {}
