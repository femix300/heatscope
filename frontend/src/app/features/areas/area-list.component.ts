import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Subject, catchError, of, switchMap, tap } from 'rxjs';

import type { AreaResponse, PaginationMetaModel } from '../../api/generated/types.gen';
import { apiErrorMessage, httpStatus } from '../../core/api-error';
import { AreasApiService, type AreaListQuery } from '../../core/api/areas-api.service';
import { formatDateTime, formatNumber } from '../../shared/format';
import { PaginationControlsComponent } from '../../shared/pagination-controls.component';
import { AreaMapService, type PreviewMapHandle } from './area-map.service';
import { geometryVertexCount } from './polygon-drawing';

type AreaSort = NonNullable<AreaListQuery['sort']>;

const PAGE_LIMIT = 10;

@Component({
  selector: 'app-area-list',
  imports: [RouterLink, PaginationControlsComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>Areas</h1>
          <p>
            Polygons you have drawn for heat analysis. Areas are geodesic, in square kilometres;
            times are shown in UTC.
          </p>
        </div>
        <a class="button" routerLink="/areas/new">New area</a>
      </header>

      @if (notice(); as message) {
        <p class="alert alert-success" role="status">{{ message }}</p>
      }
      @if (error(); as message) {
        <div class="alert alert-error" role="alert">
          <p>{{ message }}</p>
          <button type="button" class="button button-secondary" (click)="retry()">Retry</button>
        </div>
      }

      <section class="card map-card" aria-label="Map preview of listed areas">
        <div
          #mapContainer
          class="area-map"
          role="region"
          aria-label="Map showing the areas on this page"
        ></div>
        @if (mapError(); as message) {
          <p class="hint map-note">{{ message }}</p>
        } @else if (!loading() && areas().length === 0) {
          @if (pagination(); as meta) {
            @if (meta.total > 0) {
              <p class="hint map-note">
                No areas on this page to show on the map. The map is centred on Lagos.
              </p>
            } @else {
              <p class="hint map-note">
                No areas to show on the map yet. The map is centred on Lagos.
              </p>
            }
          }
        }
      </section>

      <div class="toolbar">
        <div class="field">
          <label for="area-sort">Sort by</label>
          <select id="area-sort" [value]="sort()" (change)="changeSort($event)">
            <option value="-createdAt">Newest first</option>
            <option value="createdAt">Oldest first</option>
            <option value="name">Name, A to Z</option>
            <option value="-name">Name, Z to A</option>
          </select>
        </div>
        @if (pagination(); as meta) {
          <p class="muted total">{{ meta.total }} {{ meta.total === 1 ? 'area' : 'areas' }}</p>
        }
      </div>

      <section class="card" [attr.aria-busy]="loading()">
        @if (loading() && areas().length === 0) {
          <div class="loading-state" role="status">
            <h2>Loading areas</h2>
            <p class="muted">Fetching your saved polygons.</p>
          </div>
        } @else if (areas().length === 0 && pagination(); as meta) {
          @if (meta.total > 0) {
            <div class="empty-state">
              <h2>No areas on this page</h2>
              <p class="muted">
                Page {{ meta.page }} is empty, but you have {{ meta.total }}
                {{ meta.total === 1 ? 'area' : 'areas' }} on earlier pages. They may have been
                deleted elsewhere since this page loaded.
              </p>
              <div class="pagination-row recovery-pagination">
                <app-pagination-controls [pagination]="meta" (pageChange)="changePage($event)" />
              </div>
            </div>
          } @else if (!error()) {
            <div class="empty-state">
              <h2>No areas yet</h2>
              <p class="muted">Draw your first polygon to run a heat analysis on it.</p>
              <a class="button" routerLink="/areas/new">Draw an area</a>
            </div>
          }
        } @else if (areas().length > 0) {
          <div class="table-wrap">
            <table>
              <caption class="sr-only">
                Your areas, with geodesic size, vertex count and actions
              </caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Area (km²)</th>
                  <th scope="col">Vertices</th>
                  <th scope="col">Created</th>
                  <th scope="col">Updated</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                @for (area of areas(); track area.id) {
                  <tr>
                    <th scope="row" class="area-name">{{ area.name }}</th>
                    <td>{{ formatArea(area.areaKm2) }}</td>
                    <td>{{ vertexCount(area) }}</td>
                    <td>{{ formatDate(area.createdAt) }}</td>
                    <td>{{ formatDate(area.updatedAt) }}</td>
                    <td>
                      @if (confirmDeleteId() === area.id) {
                        <div
                          class="confirm-delete"
                          role="group"
                          [attr.aria-label]="'Confirm deleting ' + area.name"
                        >
                          <span>Delete this area?</span>
                          <button
                            type="button"
                            class="button button-danger"
                            [disabled]="deletingId() === area.id"
                            [attr.aria-label]="'Confirm delete of ' + area.name"
                            (click)="deleteArea(area)"
                          >
                            {{ deletingId() === area.id ? 'Deleting...' : 'Delete' }}
                          </button>
                          <button
                            type="button"
                            class="button button-secondary"
                            [disabled]="deletingId() === area.id"
                            (click)="confirmDeleteId.set(null)"
                          >
                            Keep
                          </button>
                        </div>
                      } @else {
                        <div class="row-actions">
                          <a
                            class="button button-secondary"
                            routerLink="/analyses/new"
                            [queryParams]="{ areaId: area.id }"
                            [attr.aria-label]="'New analysis for ' + area.name"
                          >
                            New analysis
                          </a>
                          <a
                            class="button button-secondary"
                            routerLink="/monitoring/new"
                            [queryParams]="{ areaId: area.id }"
                            [attr.aria-label]="'New monitoring rule for ' + area.name"
                          >
                            Monitor
                          </a>
                          <a
                            class="button button-secondary"
                            [routerLink]="['/areas', area.id, 'edit']"
                            [attr.aria-label]="'Edit ' + area.name"
                          >
                            Edit
                          </a>
                          <button
                            type="button"
                            class="button button-secondary danger-text"
                            [attr.aria-label]="'Delete ' + area.name"
                            (click)="confirmDeleteId.set(area.id)"
                          >
                            Delete
                          </button>
                        </div>
                      }
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          @if (pagination(); as meta) {
            <div class="pagination-row">
              <app-pagination-controls [pagination]="meta" (pageChange)="changePage($event)" />
            </div>
          }
        }
      </section>
    </main>
  `,
  styles: `
    .alert {
      margin: 0 0 1rem;
    }

    .alert p {
      margin: 0 0 0.75rem;
    }

    .map-card {
      overflow: hidden;
      margin-bottom: 1.25rem;
    }

    .area-map {
      height: 320px;
      width: 100%;
      z-index: 0;
    }

    .map-note {
      margin: 0;
      padding: 0.65rem 1rem;
    }

    .total {
      margin: 0;
    }

    .area-name {
      color: var(--ink);
      font-size: 0.95rem;
      letter-spacing: normal;
      text-transform: none;
    }

    .row-actions,
    .confirm-delete {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
    }

    .row-actions .button,
    .confirm-delete .button {
      min-height: 2.2rem;
      padding: 0.35rem 0.7rem;
      font-size: 0.88rem;
    }

    .danger-text {
      color: var(--danger);
    }

    .pagination-row {
      padding: 0 1rem 1rem;
    }

    .recovery-pagination {
      display: flex;
      justify-content: center;
      padding: 0;
    }

    @media (max-width: 720px) {
      .area-map {
        height: 240px;
      }
    }
  `,
})
export class AreaListComponent implements OnInit, OnDestroy {
  private readonly areasApi = inject(AreasApiService);
  private readonly areaMap = inject(AreaMapService);
  private readonly route = inject(ActivatedRoute);
  private readonly destroyRef = inject(DestroyRef);

  @ViewChild('mapContainer', { static: true })
  private readonly mapContainer!: ElementRef<HTMLDivElement>;

  protected readonly areas = signal<AreaResponse[]>([]);
  protected readonly pagination = signal<PaginationMetaModel | null>(null);
  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly notice = signal<string | null>(noticeFromQuery(this.route));
  protected readonly sort = signal<AreaSort>('-createdAt');
  protected readonly confirmDeleteId = signal<string | null>(null);
  protected readonly deletingId = signal<string | null>(null);
  protected readonly mapError = signal<string | null>(null);

  private readonly page = signal(1);
  private readonly mapHandle = signal<PreviewMapHandle | null>(null);
  private readonly loadRequests = new Subject<{ page: number; sort: AreaSort }>();
  private destroyed = false;

  constructor() {
    effect(() => {
      this.mapHandle()?.setAreas(this.areas());
    });

    this.loadRequests
      .pipe(
        tap(() => {
          this.loading.set(true);
          this.error.set(null);
        }),
        switchMap((query) =>
          this.areasApi.list({ page: query.page, limit: PAGE_LIMIT, sort: query.sort }).pipe(
            catchError((error: unknown) => {
              this.error.set(apiErrorMessage(error, 'Could not load your areas. Try again.'));
              return of(null);
            }),
          ),
        ),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((result) => {
        this.loading.set(false);
        if (result) {
          this.areas.set(result.items);
          this.pagination.set(result.pagination);
          this.page.set(result.pagination.page);
        }
      });
  }

  ngOnInit(): void {
    this.requestLoad();
    void this.createMap();
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.mapHandle()?.remove();
    this.mapHandle.set(null);
  }

  protected retry(): void {
    this.requestLoad();
  }

  protected changeSort(event: Event): void {
    const value = (event.target as HTMLSelectElement).value;
    if (isAreaSort(value)) {
      this.sort.set(value);
      this.page.set(1);
      this.confirmDeleteId.set(null);
      this.requestLoad();
    }
  }

  protected changePage(page: number): void {
    if (page < 1) {
      return;
    }
    this.page.set(page);
    this.confirmDeleteId.set(null);
    this.requestLoad();
  }

  protected deleteArea(area: AreaResponse): void {
    this.deletingId.set(area.id);
    this.error.set(null);
    this.areasApi
      .delete(area.id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (message) => {
          this.deletingId.set(null);
          this.confirmDeleteId.set(null);
          this.notice.set(message);
          this.reloadAfterRemoval(this.areas().length <= 1);
        },
        error: (error: unknown) => {
          this.deletingId.set(null);
          this.confirmDeleteId.set(null);
          if (httpStatus(error) === 404) {
            this.notice.set(`"${area.name}" was already deleted, so the list has been refreshed.`);
            const wasLastOnPage = this.areas().length <= 1;
            this.areas.update((areas) => areas.filter((item) => item.id !== area.id));
            this.reloadAfterRemoval(wasLastOnPage);
          } else {
            this.error.set(apiErrorMessage(error, `Could not delete "${area.name}". Try again.`));
          }
        },
      });
  }

  protected formatArea(areaKm2: number): string {
    return formatNumber(areaKm2, 2);
  }

  protected formatDate(value: string): string {
    return formatDateTime(value);
  }

  protected vertexCount(area: AreaResponse): number {
    return geometryVertexCount(area.geometry);
  }

  private reloadAfterRemoval(wasLastOnPage: boolean): void {
    if (wasLastOnPage && this.page() > 1) {
      this.page.update((page) => page - 1);
    }
    this.requestLoad();
  }

  private requestLoad(): void {
    this.loadRequests.next({ page: this.page(), sort: this.sort() });
  }

  private async createMap(): Promise<void> {
    try {
      const handle = await this.areaMap.createPreview(this.mapContainer.nativeElement);
      if (this.destroyed) {
        handle.remove();
        return;
      }
      this.mapHandle.set(handle);
    } catch {
      this.mapError.set('The map preview could not be loaded. Your areas are listed below.');
    }
  }
}

function isAreaSort(value: string): value is AreaSort {
  return value === 'createdAt' || value === '-createdAt' || value === 'name' || value === '-name';
}

function noticeFromQuery(route: ActivatedRoute): string | null {
  switch (route.snapshot.queryParamMap.get('notice')) {
    case 'created':
      return 'Area created.';
    case 'updated':
      return 'Area updated.';
    default:
      return null;
  }
}
