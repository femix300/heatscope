import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import type { GeoJSON, Map as LeafletMap } from 'leaflet';

import { loadLeaflet, type Leaflet } from '../../core/leaflet';
import type {
  CellProperties,
  DataMode,
  HeatThresholds,
  HeatmapFeatureCollection,
} from '../../api/generated/types.gen';
import { cellPopupLines, cellStyle, heatmapLegend, syntheticNote } from './heatmap';

@Component({
  selector: 'app-analysis-heatmap',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <figure class="heatmap">
      <div #mapContainer class="map" role="img" [attr.aria-label]="mapLabel()"></div>
      @if (mapError(); as message) {
        <p class="alert alert-warning" role="alert">{{ message }}</p>
      }
      @if (!compact()) {
        <figcaption class="legend">
          <h3>Heat bands by cell mean temperature</h3>
          <ul>
            @for (entry of legend(); track entry.band) {
              <li>
                <span class="swatch" [style.background]="entry.color" aria-hidden="true"></span>
                <strong>{{ entry.label }}</strong>
                @if (entry.threshold) {
                  {{ entry.threshold }}
                }
              </li>
            }
          </ul>
          @if (!heatThresholds()) {
            <p class="synthetic-note">
              Heat-band thresholds were not recorded for this older analysis, so bands are shown by
              name only.
            </p>
          }
          <p class="synthetic-note">{{ note() }}</p>
          <p class="hint">Select a cell on the map for its mean, minimum, maximum, and area.</p>
        </figcaption>
      }
    </figure>
  `,
  styles: `
    :host {
      --hs-text: var(--text, var(--ink, #f0f0f0));
      --hs-muted: var(--muted, #b8b8b8);
      --hs-accent: var(--accent, #e8ff47);
      --hs-border: var(--border, #2a2a2a);
      --hs-display: var(--font-display, 'Bricolage Grotesque', Inter, system-ui, sans-serif);
      --hs-body: var(--font-body, Inter, system-ui, sans-serif);
      --hs-mono: var(--font-mono, 'IBM Plex Mono', ui-monospace, monospace);
      display: block;
      color: var(--hs-text);
      font-family: var(--hs-body);
    }
    .heatmap {
      margin: 0;
    }
    .map {
      height: 26rem;
      border: 1px solid var(--hs-border);
      border-radius: 14px;
      overflow: hidden;
      background: #141414;
    }
    /* Inverting OSM tiles keeps the basemap dark without changing provider
       or attribution; heat cells are a separate overlay pane. */
    :host ::ng-deep .leaflet-tile-pane {
      filter: invert(86%) hue-rotate(180deg) saturate(0.45) brightness(1.18) contrast(1.02);
    }
    :host ::ng-deep .leaflet-tooltip {
      border-color: #2a2a2a;
      background: #1c1c1c;
      color: #f0f0f0;
    }
    /* Heat cells fade in as Leaflet draws them, briefly staggered. */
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
    .legend {
      margin-top: 1rem;
    }
    .legend h3 {
      margin: 0 0 0.6rem;
      font-family: var(--hs-display);
      font-size: 1rem;
      letter-spacing: -0.02em;
    }
    .legend ul {
      display: flex;
      flex-wrap: wrap;
      gap: 0.55rem 1.3rem;
      margin: 0;
      padding: 0;
      list-style: none;
      font-family: var(--hs-mono);
      font-size: 0.85rem;
    }
    .legend li {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
    }
    .swatch {
      width: 1rem;
      height: 1rem;
      border: 1px solid rgb(240 240 240 / 35%);
      border-radius: 4px;
    }
    .synthetic-note {
      margin: 0.8rem 0 0.3rem;
      color: #fcd34d;
      font-weight: 650;
    }
    .hint {
      color: var(--hs-muted);
      font-size: 0.88rem;
    }
    .alert {
      border-radius: 14px;
      padding: 0.9rem 1rem;
    }
    .alert-warning {
      border: 1px solid rgb(245 158 11 / 55%);
      background: rgb(245 158 11 / 12%);
      color: #fcd34d;
    }
    @media (max-width: 720px) {
      .map {
        height: 20rem;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      :host ::ng-deep .leaflet-overlay-pane path {
        animation: none !important;
      }
    }
  `,
})
export class AnalysisHeatmapComponent implements AfterViewInit {
  readonly heatmap = input.required<HeatmapFeatureCollection>();
  readonly dataMode = input.required<DataMode>();
  readonly containsSynthetic = input.required<boolean>();
  readonly heatThresholds = input<HeatThresholds | null>(null);
  // Compact hides the full legend where a summary surface (dashboard hero)
  // already labels the data mode; analysis detail keeps the full legend.
  readonly compact = input(false);

  private readonly destroyRef = inject(DestroyRef);
  private readonly mapContainer = viewChild.required<ElementRef<HTMLElement>>('mapContainer');

  protected readonly legend = computed(() => heatmapLegend(this.heatThresholds()));
  protected readonly mapError = signal<string | null>(null);
  protected readonly note = computed(() =>
    syntheticNote(this.dataMode(), this.containsSynthetic()),
  );
  protected readonly mapLabel = computed(() => {
    const summary = `Heatmap of ${this.heatmap().features.length} grid cells coloured by heat band. ${this.note()}`;
    // Compact surfaces have no legend or results table; the surrounding
    // summary and its link to the full analysis carry that information.
    return this.compact()
      ? `${summary} Open the full analysis for the legend and results table.`
      : `${summary} A table with the same results follows the map.`;
  });

  private leaflet: Leaflet | null = null;
  private map: LeafletMap | null = null;
  private layer: GeoJSON<CellProperties> | null = null;
  private viewReady = false;
  private destroyed = false;

  constructor() {
    effect(() => {
      // Re-render when a different result set is bound to the same component.
      this.heatmap();
      this.dataMode();
      this.heatThresholds();
      if (this.viewReady) {
        void this.render();
      }
    });
    this.destroyRef.onDestroy(() => {
      this.destroyed = true;
      this.map?.remove();
      this.map = null;
      this.layer = null;
    });
  }

  ngAfterViewInit(): void {
    this.viewReady = true;
    void this.render();
  }

  private async render(): Promise<void> {
    try {
      // Dynamic import keeps Leaflet out of the initial bundle and lets the
      // component degrade to its legend and table where maps cannot run.
      this.leaflet ??= await loadLeaflet();
      if (this.destroyed) {
        return;
      }
      const L = this.leaflet;
      this.map ??= this.createMap(L);
      this.layer?.remove();
      const mode = this.dataMode();
      const thresholds = this.heatThresholds();
      this.layer = L.geoJSON<CellProperties>(
        this.heatmap() as unknown as Parameters<typeof L.geoJSON>[0],
        {
          style: (feature) =>
            feature ? cellStyle(feature.properties) : { color: '#5d6b7a', weight: 1 },
          onEachFeature: (feature, layer) => {
            const lines = cellPopupLines(feature.properties, mode, thresholds);
            layer.bindPopup(popupContent(lines));
            layer.bindTooltip(lines[0] ?? '', { sticky: true });
          },
        },
      );
      this.layer.addTo(this.map);
      const bounds = this.layer.getBounds();
      if (bounds.isValid()) {
        this.map.fitBounds(bounds, { padding: [56, 56], maxZoom: 15 });
      }
      this.mapError.set(null);
    } catch {
      if (!this.destroyed) {
        this.mapError.set(
          this.compact()
            ? 'The map could not be drawn in this browser. The summary beside it carries the key figures; open the full analysis for the legend and results table.'
            : 'The map could not be drawn in this browser. The legend above and the results table below carry the same information.',
        );
      }
    }
  }

  private createMap(L: Leaflet): LeafletMap {
    const map = L.map(this.mapContainer().nativeElement, { scrollWheelZoom: false });
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map);
    return map;
  }
}

function popupContent(lines: string[]): HTMLElement {
  const container = document.createElement('div');
  lines.forEach((line, index) => {
    const element = document.createElement(index === 0 ? 'strong' : 'div');
    element.textContent = line;
    container.appendChild(element);
  });
  return container;
}
