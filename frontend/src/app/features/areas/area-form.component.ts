import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  OnDestroy,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  AbstractControl,
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  ValidationErrors,
} from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { finalize, type Subscription } from 'rxjs';

import type { AreaUpdate } from '../../api/generated/types.gen';
import { apiErrorMessage, apiFieldErrors, httpStatus } from '../../core/api-error';
import { AreasApiService } from '../../core/api/areas-api.service';
import { AreaMapService, type DrawingMapHandle } from './area-map.service';
import {
  holeRingsToVertices,
  sameVertex,
  sameVertices,
  shellRingToVertices,
  validateVertices,
  verticesToPolygon,
  type LatLngVertex,
} from './polygon-drawing';

const NAME_MAX_LENGTH = 120;

@Component({
  selector: 'app-area-form',
  imports: [ReactiveFormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>{{ isEdit() ? 'Edit area' : 'New area' }}</h1>
          <p>
            {{
              isEdit()
                ? 'Rename the area, or redraw its polygon. Saving without touching the vertices keeps the stored geometry exactly as it is.'
                : 'Name the area, then click the map to place polygon vertices around the place you want to analyse.'
            }}
          </p>
        </div>
        <a class="button button-secondary" routerLink="/areas">Back to areas</a>
      </header>

      @if (loadingArea()) {
        <section class="card loading-state" role="status">
          <h2>Loading area</h2>
          <p class="muted">Fetching the saved polygon.</p>
          <div class="skeleton-rows" aria-hidden="true">
            <span></span><span></span><span></span>
          </div>
        </section>
      } @else if (loadError(); as message) {
        <section class="card empty-state">
          <h2>Could not load this area</h2>
          <p class="alert alert-error" role="alert">{{ message }}</p>
          <div class="actions">
            <button type="button" class="button" (click)="loadArea()">Retry</button>
            <a class="button button-secondary" routerLink="/areas">Back to areas</a>
          </div>
        </section>
      } @else {
        @if (formError(); as message) {
          <p class="alert alert-error" role="alert">{{ message }}</p>
        }

        <form [formGroup]="form" (ngSubmit)="submit()" novalidate>
          <section class="card form-card">
            <div class="field">
              <label for="area-name">Name</label>
              <input
                id="area-name"
                type="text"
                autocomplete="off"
                maxlength="160"
                formControlName="name"
                [attr.aria-invalid]="nameError() ? 'true' : null"
                [attr.aria-describedby]="nameError() ? 'area-name-error' : 'area-name-hint'"
              />
              @if (nameError(); as message) {
                <span id="area-name-error" class="field-error">{{ message }}</span>
              } @else {
                <span id="area-name-hint" class="hint">
                  Up to {{ nameMaxLength }} characters, for example "Ikeja GRA".
                </span>
              }
            </div>

            <div class="field">
              <span class="field-label" id="polygon-label">Polygon</span>
              <p class="hint" id="polygon-instructions">
                Click the map to add vertices in order around the boundary, then finish the polygon.
                The ring is closed back to the first vertex for you. You can also type a latitude
                and longitude below and press Enter to add that vertex without the map.
              </p>
              <div
                #mapContainer
                class="area-map"
                role="region"
                aria-label="Map for drawing the area polygon, centred on Lagos"
                aria-describedby="polygon-instructions"
              ></div>
              @if (mapError(); as message) {
                <p class="hint">{{ message }}</p>
              }

              <p class="status" aria-live="polite">{{ statusText() }}</p>
              <p class="hint coordinates">{{ coordinateText() }}</p>
              @if (geometryError(); as message) {
                <p class="field-error" role="alert">{{ message }}</p>
              }
              @if (hasHoles()) {
                <p class="hint">
                  This area's stored geometry has holes.
                  {{
                    geometryChanged()
                      ? 'You have changed the vertices, so the holes are no longer drawn: saving replaces the geometry with the single ring drawn here and the holes are dropped.'
                      : 'They are drawn as cut-outs on the map. Saving now only updates the name, so the holes are preserved. Changing any vertex replaces the geometry with a single ring and drops the holes.'
                  }}
                </p>
              }

              <div class="actions" role="group" aria-label="Polygon drawing controls">
                @if (finished()) {
                  <button
                    type="button"
                    class="button button-secondary"
                    [disabled]="submitting()"
                    (click)="resumeDrawing()"
                  >
                    Resume drawing
                  </button>
                } @else {
                  <button
                    type="button"
                    class="button button-secondary"
                    [disabled]="submitting() || vertices().length < 3"
                    (click)="finishPolygon()"
                  >
                    Finish polygon
                  </button>
                }
                <button
                  type="button"
                  class="button button-secondary"
                  [disabled]="submitting() || vertices().length === 0"
                  (click)="undoVertex()"
                >
                  Undo vertex
                </button>
                <button
                  type="button"
                  class="button button-secondary"
                  [disabled]="submitting() || vertices().length === 0"
                  (click)="clearVertices()"
                >
                  Clear polygon
                </button>
              </div>
            </div>

            <fieldset class="coordinate-entry" [formGroup]="coordinateForm">
              <legend>Add a vertex by coordinates</legend>
              <div class="coordinate-fields">
                <div class="field">
                  <label for="vertex-latitude">Latitude</label>
                  <input
                    id="vertex-latitude"
                    type="number"
                    step="any"
                    min="-90"
                    max="90"
                    formControlName="latitude"
                    (keydown.enter)="onCoordinateEnter($event)"
                  />
                </div>
                <div class="field">
                  <label for="vertex-longitude">Longitude</label>
                  <input
                    id="vertex-longitude"
                    type="number"
                    step="any"
                    min="-180"
                    max="180"
                    formControlName="longitude"
                    (keydown.enter)="onCoordinateEnter($event)"
                  />
                </div>
                <button
                  type="button"
                  class="button button-secondary"
                  [disabled]="submitting()"
                  (click)="addCoordinateVertex()"
                >
                  Add vertex
                </button>
              </div>
            </fieldset>

            <div class="actions form-actions">
              <button type="submit" class="button" [disabled]="submitting()">
                {{ submitting() ? 'Saving...' : isEdit() ? 'Save changes' : 'Create area' }}
              </button>
              <a class="button button-secondary" routerLink="/areas">Cancel</a>
            </div>
          </section>
        </form>
      }
    </main>
  `,
  styles: `
    .alert {
      margin: 0 0 1rem;
    }

    .form-card {
      padding: 1.5rem;
    }

    .field-label {
      font-weight: 700;
    }

    .area-map {
      height: 440px;
      width: 100%;
      margin-top: 0.5rem;
      border: 1px solid var(--border);
      border-radius: 12px;
      z-index: 0;
    }

    .status {
      margin: 0.75rem 0 0.25rem;
      font-weight: 600;
    }

    .coordinates {
      margin: 0 0 0.5rem;
      font-variant-numeric: tabular-nums;
    }

    .actions {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
      margin-top: 0.85rem;
    }

    .form-actions {
      margin-top: 1.25rem;
      padding-top: 1.25rem;
      border-top: 1px solid var(--border);
    }

    .coordinate-entry {
      margin: 0;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 1rem;
    }

    .coordinate-entry legend {
      padding: 0 0.35rem;
      font-weight: 700;
    }

    .coordinate-fields {
      display: grid;
      grid-template-columns: 1fr 1fr auto;
      align-items: end;
      gap: 0.85rem;
    }

    .coordinate-fields .field {
      margin-bottom: 0;
    }

    @media (max-width: 720px) {
      .area-map {
        height: 320px;
      }

      .coordinate-fields {
        grid-template-columns: 1fr;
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

    .area-map,
    .map {
      border: 1px solid var(--hs-border, #2a2a2a);
      border-radius: 14px;
      background: #141414;
      overflow: hidden;
    }
    /* Inverting OSM tiles keeps the basemap dark without changing provider
       or attribution; overlay polygons/cells are a separate pane. */
    :host ::ng-deep .leaflet-tile-pane {
      filter: invert(90%) hue-rotate(180deg) saturate(0.35) brightness(0.92) contrast(0.95);
    }
    :host ::ng-deep .leaflet-tooltip {
      border-color: #2a2a2a;
      background: #1c1c1c;
      color: #f0f0f0;
    }
    /* Cells and polygons fade in as Leaflet draws them. */
    :host ::ng-deep .leaflet-overlay-pane path {
      animation: hs-cell-in 450ms ease-out both;
    }
    :host ::ng-deep .leaflet-overlay-pane path:nth-of-type(2) {
      animation-delay: 40ms;
    }
    :host ::ng-deep .leaflet-overlay-pane path:nth-of-type(3) {
      animation-delay: 80ms;
    }
    :host ::ng-deep .leaflet-overlay-pane path:nth-of-type(4) {
      animation-delay: 120ms;
    }
    :host ::ng-deep .leaflet-overlay-pane path:nth-of-type(5) {
      animation-delay: 160ms;
    }
    :host ::ng-deep .leaflet-overlay-pane path:nth-of-type(n + 6) {
      animation-delay: 200ms;
    }
    @keyframes hs-cell-in {
      from {
        opacity: 0;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      :host ::ng-deep .leaflet-overlay-pane path {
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

    .form-card {
      max-width: none;
    }
    .coordinates {
      font-family: var(--hs-mono);
      font-size: 0.85rem;
    }
    .status {
      color: var(--hs-accent);
    }
  `,
})
export class AreaFormComponent implements OnDestroy {
  readonly areaId = input<string>();

  private readonly areasApi = inject(AreasApiService);
  private readonly areaMap = inject(AreaMapService);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  private readonly mapContainer = viewChild<ElementRef<HTMLDivElement>>('mapContainer');

  protected readonly nameMaxLength = NAME_MAX_LENGTH;
  protected readonly form = new FormGroup({
    name: new FormControl('', {
      nonNullable: true,
      validators: [trimmedRequired, trimmedMaxLength(NAME_MAX_LENGTH)],
    }),
  });
  protected readonly coordinateForm = new FormGroup({
    latitude: new FormControl<number | null>(null),
    longitude: new FormControl<number | null>(null),
  });

  protected readonly vertices = signal<LatLngVertex[]>([]);
  protected readonly finished = signal(false);
  protected readonly hover = signal<LatLngVertex | null>(null);
  protected readonly loadingArea = signal(false);
  protected readonly loadError = signal<string | null>(null);
  protected readonly submitting = signal(false);
  protected readonly formError = signal<string | null>(null);
  protected readonly geometryError = signal<string | null>(null);
  protected readonly mapError = signal<string | null>(null);

  private readonly originalVertices = signal<LatLngVertex[]>([]);
  private readonly holes = signal<LatLngVertex[][]>([]);
  private readonly mapHandle = signal<DrawingMapHandle | null>(null);
  // The container element the current handle (or in-flight creation) belongs
  // to. The template destroys and recreates the map div whenever the loading
  // or error branch replaces the form, so element identity, not the handle,
  // decides whether the live map is still on screen.
  private mapElement: HTMLElement | null = null;
  private mapGeneration = 0;
  private loadGeneration = 0;
  private loadSubscription: Subscription | null = null;
  private destroyed = false;
  private loadedAreaId: string | null = null;

  protected readonly isEdit = computed(() => this.areaId() !== undefined);
  protected readonly geometryChanged = computed(
    () => !sameVertices(this.vertices(), this.originalVertices()),
  );
  protected readonly hasHoles = computed(() => this.holes().length > 0);
  // Holes are only drawn while the shell is untouched: once a vertex changes,
  // saving replaces the geometry with a single ring, so showing cut-outs
  // would promise geometry that is about to be dropped. Undoing back to the
  // stored vertices draws them again, matching the rename-only save.
  private readonly visibleHoles = computed<LatLngVertex[][]>(() =>
    this.geometryChanged() ? [] : this.holes(),
  );
  protected readonly statusText = computed(() => {
    const count = this.vertices().length;
    const noun = count === 1 ? 'vertex' : 'vertices';
    if (count === 0) {
      return 'No vertices yet. Click the map to place the first vertex.';
    }
    return this.finished()
      ? `${count} ${noun}. Polygon finished; resume drawing to add more vertices.`
      : `${count} ${noun} placed. ${count < 3 ? 'Add at least three distinct vertices.' : 'Finish the polygon when the boundary is complete.'}`;
  });
  protected readonly coordinateText = computed(() => {
    const hover = this.hover();
    if (hover) {
      return `Cursor: ${formatCoordinate(hover)}`;
    }
    const last = this.vertices()[this.vertices().length - 1];
    return last ? `Last vertex: ${formatCoordinate(last)}` : 'Coordinates appear here as you draw.';
  });

  constructor() {
    effect(() => {
      const element = this.mapContainer()?.nativeElement ?? null;
      if (element === this.mapElement) {
        return;
      }
      // The container was destroyed or replaced (loading branch, error
      // branch, route reuse): the old handle points at a detached div, so
      // remove it and build a fresh map in the live container. Bumping the
      // generation also invalidates any creation still in flight for the
      // previous container.
      this.mapGeneration += 1;
      this.mapElement = element;
      untracked(() => {
        this.mapHandle()?.remove();
        this.mapHandle.set(null);
        this.hover.set(null);
      });
      if (element) {
        void this.createMap(element, this.mapGeneration);
      }
    });
    effect(() => {
      this.mapHandle()?.setVertices(this.vertices(), this.finished(), this.visibleHoles());
    });
    effect(() => {
      // The edit route reuses this component when only the id changes.
      const areaId = this.areaId();
      if (areaId !== undefined && areaId !== this.loadedAreaId) {
        this.loadArea();
      }
    });
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.mapGeneration += 1;
    this.loadGeneration += 1;
    this.mapElement = null;
    this.mapHandle()?.remove();
    this.mapHandle.set(null);
  }

  protected loadArea(): void {
    const areaId = this.areaId();
    if (areaId === undefined) {
      return;
    }
    // Edit-to-edit navigation can leave an earlier GET in flight. Cancel it
    // and stamp this load with a generation, so a response that still lands
    // out of order can never overwrite the current area's form (which would
    // then be PATCHed onto the wrong id on save).
    this.loadGeneration += 1;
    const generation = this.loadGeneration;
    this.loadSubscription?.unsubscribe();
    this.loadedAreaId = areaId;
    this.loadingArea.set(true);
    this.loadError.set(null);
    this.formError.set(null);
    this.geometryError.set(null);
    this.form.reset({ name: '' });
    this.coordinateForm.reset();
    this.vertices.set([]);
    this.originalVertices.set([]);
    this.holes.set([]);
    this.finished.set(false);
    this.loadSubscription = this.areasApi
      .get(areaId)
      .pipe(
        finalize(() => {
          // Only the current load may end the loading state; a superseded
          // load finalizing late must not reveal the form mid-fetch.
          if (generation === this.loadGeneration && !this.destroyed) {
            this.loadingArea.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (area) => {
          if (generation !== this.loadGeneration || this.destroyed) {
            return;
          }
          const vertices = shellRingToVertices(area.geometry);
          this.form.controls.name.setValue(area.name);
          this.vertices.set(vertices);
          this.originalVertices.set(vertices);
          this.holes.set(holeRingsToVertices(area.geometry));
          this.finished.set(true);
          // When the container survives the load the handle is already live;
          // when it is recreated, createMap fits once the new map exists.
          this.mapHandle()?.fitToVertices(vertices);
        },
        error: (error: unknown) => {
          if (generation !== this.loadGeneration || this.destroyed) {
            return;
          }
          this.loadError.set(
            httpStatus(error) === 404
              ? 'This area does not exist, or it was already deleted.'
              : apiErrorMessage(error, 'Could not load this area. Try again.'),
          );
        },
      });
  }

  protected nameError(): string | null {
    const control = this.form.controls.name;
    if (!control.touched || !control.errors) {
      return null;
    }
    if (typeof control.errors['server'] === 'string') {
      return control.errors['server'];
    }
    if (control.errors['required']) {
      return 'Give the area a name.';
    }
    if (control.errors['maxlength']) {
      return `Use at most ${NAME_MAX_LENGTH} characters.`;
    }
    return 'Check the name.';
  }

  protected addVertex(vertex: LatLngVertex): void {
    if (this.submitting() || this.loadingArea()) {
      return;
    }
    if (this.finished()) {
      this.geometryError.set('The polygon is finished. Resume drawing to add more vertices.');
      return;
    }
    const last = this.vertices()[this.vertices().length - 1];
    if (last && sameVertex(last, vertex)) {
      this.geometryError.set('That point duplicates the last vertex, so it was not added.');
      return;
    }
    this.geometryError.set(null);
    this.vertices.update((vertices) => [...vertices, vertex]);
  }

  protected onCoordinateEnter(event: Event): void {
    // Enter inside the coordinate fields adds the typed vertex; without this
    // the browser implicitly submits the form and the vertex is lost.
    event.preventDefault();
    this.addCoordinateVertex();
  }

  protected addCoordinateVertex(): void {
    const { latitude, longitude } = this.coordinateForm.getRawValue();
    if (
      latitude === null ||
      longitude === null ||
      !Number.isFinite(latitude) ||
      !Number.isFinite(longitude)
    ) {
      this.geometryError.set('Enter both a latitude and a longitude to add a vertex.');
      return;
    }
    if (latitude < -90 || latitude > 90) {
      this.geometryError.set('Latitude must be between -90 and 90.');
      return;
    }
    if (longitude < -180 || longitude > 180) {
      this.geometryError.set('Longitude must be between -180 and 180.');
      return;
    }
    this.addVertex({ lat: latitude, lng: longitude });
    if (!this.geometryError()) {
      this.coordinateForm.reset();
    }
  }

  protected undoVertex(): void {
    this.geometryError.set(null);
    this.finished.set(false);
    this.vertices.update((vertices) => vertices.slice(0, -1));
  }

  protected clearVertices(): void {
    this.geometryError.set(null);
    this.finished.set(false);
    this.vertices.set([]);
  }

  protected finishPolygon(): void {
    const error = validateVertices(this.vertices());
    if (error) {
      this.geometryError.set(error);
      return;
    }
    this.geometryError.set(null);
    this.finished.set(true);
  }

  protected resumeDrawing(): void {
    this.geometryError.set(null);
    this.finished.set(false);
  }

  protected submit(): void {
    if (this.loadingArea()) {
      return;
    }
    this.formError.set(null);
    this.geometryError.set(null);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const name = this.form.controls.name.value.trim();
    const areaId = this.areaId();

    if (areaId === undefined) {
      const error = validateVertices(this.vertices());
      if (error) {
        this.geometryError.set(error);
        return;
      }
      this.submitting.set(true);
      this.areasApi
        .create({ name, geometry: verticesToPolygon(this.vertices()) })
        .pipe(
          finalize(() => this.submitting.set(false)),
          takeUntilDestroyed(this.destroyRef),
        )
        .subscribe({
          next: () => void this.router.navigate(['/areas'], { queryParams: { notice: 'created' } }),
          error: (error: unknown) => this.showServerErrors(error, 'Could not create the area.'),
        });
      return;
    }

    const payload: AreaUpdate = { name };
    if (this.geometryChanged()) {
      const error = validateVertices(this.vertices());
      if (error) {
        this.geometryError.set(error);
        return;
      }
      payload.geometry = verticesToPolygon(this.vertices());
    }
    this.submitting.set(true);
    this.areasApi
      .update(areaId, payload)
      .pipe(
        finalize(() => this.submitting.set(false)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: () => void this.router.navigate(['/areas'], { queryParams: { notice: 'updated' } }),
        error: (error: unknown) => {
          if (httpStatus(error) === 404) {
            this.formError.set('This area no longer exists, so the changes were not saved.');
          } else {
            this.showServerErrors(error, 'Could not save the area.');
          }
        },
      });
  }

  private showServerErrors(error: unknown, fallback: string): void {
    const unmapped: string[] = [];
    for (const [field, issue] of apiFieldErrors(error)) {
      if (field === 'name') {
        const control = this.form.controls.name;
        control.setErrors({ ...(control.errors ?? {}), server: issue });
        control.markAsTouched();
      } else if (field === 'geometry' || field.startsWith('geometry.')) {
        this.geometryError.set(issue);
      } else {
        unmapped.push(issue);
      }
    }
    if (unmapped.length > 0 || (!this.geometryError() && !this.nameError())) {
      this.formError.set(unmapped[0] ?? apiErrorMessage(error, fallback));
    }
  }

  private async createMap(element: HTMLElement, generation: number): Promise<void> {
    this.mapError.set(null);
    try {
      const handle = await this.areaMap.createDrawing(element, {
        onVertex: (vertex) => this.addVertex(vertex),
        onHover: (vertex) => this.hover.set(vertex),
      });
      // Creation is async (Leaflet loads lazily): if the container changed
      // or the component was destroyed meanwhile, this handle belongs to a
      // detached div and must not become the live map.
      if (this.destroyed || generation !== this.mapGeneration || this.mapElement !== element) {
        handle.remove();
        return;
      }
      this.mapHandle.set(handle);
      if (this.vertices().length > 0) {
        handle.fitToVertices(this.vertices());
      }
    } catch {
      if (!this.destroyed && generation === this.mapGeneration && this.mapElement === element) {
        this.mapError.set(
          'The map could not be loaded. You can still add vertices by coordinates below.',
        );
      }
    }
  }
}

function trimmedRequired(control: AbstractControl<string>): ValidationErrors | null {
  return control.value.trim() ? null : { required: true };
}

function trimmedMaxLength(maxLength: number) {
  return (control: AbstractControl<string>): ValidationErrors | null =>
    control.value.trim().length > maxLength
      ? { maxlength: { requiredLength: maxLength, actualLength: control.value.trim().length } }
      : null;
}

function formatCoordinate(vertex: LatLngVertex): string {
  return `${vertex.lat.toFixed(6)}, ${vertex.lng.toFixed(6)}`;
}
