import { ChangeDetectionStrategy, Component, input, output } from '@angular/core';

import type { PaginationMetaModel } from '../api/generated/types.gen';

@Component({
  selector: 'app-pagination-controls',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (pagination().totalPages > 1) {
      <nav class="pagination" aria-label="Pagination">
        <button
          type="button"
          class="button button-secondary"
          [disabled]="pagination().page <= 1"
          (click)="pageChange.emit(pagination().page - 1)"
        >
          Previous
        </button>
        <span>Page {{ pagination().page }} of {{ pagination().totalPages }}</span>
        <button
          type="button"
          class="button button-secondary"
          [disabled]="pagination().page >= pagination().totalPages"
          (click)="pageChange.emit(pagination().page + 1)"
        >
          Next
        </button>
      </nav>
    }
  `,
  styles: `
    .pagination {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      gap: 0.75rem;
      margin-top: 1rem;
      color: var(--muted);
      font-size: 0.9rem;
    }
  `,
})
export class PaginationControlsComponent {
  readonly pagination = input.required<PaginationMetaModel>();
  readonly pageChange = output<number>();
}
