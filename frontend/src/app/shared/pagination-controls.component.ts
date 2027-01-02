import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

import type { PaginationMetaModel } from '../api/generated/types.gen';

@Component({
  selector: 'app-pagination-controls',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (visible()) {
      <nav class="pagination" aria-label="Pagination">
        <button
          type="button"
          class="button button-secondary"
          [disabled]="pagination().page <= 1"
          (click)="pageChange.emit(1)"
        >
          First
        </button>
        <button
          type="button"
          class="button button-secondary"
          [disabled]="pagination().page <= 1"
          (click)="pageChange.emit(pagination().page - 1)"
        >
          Previous
        </button>
        <span class="page-label"
          >Page {{ pagination().page }} of {{ pagination().totalPages }}</span
        >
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
    .page-label {
      font-family: var(--font-mono);
      font-size: 0.8rem;
    }
    .pagination .button {
      min-height: 2.35rem;
      font-size: 0.9rem;
    }
  `,
})
export class PaginationControlsComponent {
  readonly pagination = input.required<PaginationMetaModel>();
  readonly pageChange = output<number>();

  // A page beyond the last one (items deleted elsewhere emptied it) reports
  // totalPages below page, possibly 1 or 0. The controls must still render
  // then, or there is no way back to the pages that hold the items.
  protected readonly visible = computed(
    () => this.pagination().totalPages > 1 || this.pagination().page > 1,
  );
}
