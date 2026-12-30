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
    </figure>
  `,
  styles: `
    .heatmap {
      margin: 0;
    }
    .map {
      height: 26rem;
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      background: var(--surface-muted);
    }
    .legend {
      margin-top: 0.9rem;
    }
    .legend h3 {
      margin: 0 0 0.5rem;
      font-size: 0.98rem;
    }
    .legend ul {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 1.2rem;
      margin: 0;
      padding: 0;
      list-style: none;
    }
    .legend li {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
    }
    .swatch {
      width: 1rem;
      height: 1rem;
      border: 1px solid rgb(23 32 43 / 35%);
      border-radius: 4px;
    }
    .synthetic-note {
      margin: 0.7rem 0 0.3rem;
      font-weight: 650;
    }
    @media (max-width: 720px) {
      .map {
        height: 20rem;
      }
    }
  `,
})
export class AnalysisHeatmapComponent implements AfterViewInit {
  readonly heatmap = input.required<HeatmapFeatureCollection>();
  readonly dataMode = input.required<DataMode>();
  readonly containsSynthetic = input.required<boolean>();
  readonly heatThresholds = input<HeatThresholds | null>(null);

  private readonly destroyRef = inject(DestroyRef);
  private readonly mapContainer = viewChild.required<ElementRef<HTMLElement>>('mapContainer');

  protected readonly legend = computed(() => heatmapLegend(this.heatThresholds()));
  protected readonly mapError = signal<string | null>(null);
  protected readonly note = computed(() =>
    syntheticNote(this.dataMode(), this.containsSynthetic()),
  );
  protected readonly mapLabel = computed(
    () =>
      `Heatmap of ${this.heatmap().features.length} grid cells coloured by heat band. ${this.note()} A table with the same results follows the map.`,
  );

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
        this.map.fitBounds(bounds, { padding: [16, 16] });
      }
      this.mapError.set(null);
    } catch {
      if (!this.destroyed) {
        this.mapError.set(
          'The map could not be drawn in this browser. The legend above and the results table below carry the same information.',
        );
      }
    }
  }

  private createMap(L: Leaflet): LeafletMap {
    const map = L.map(this.mapContainer().nativeElement, { scrollWheelZoom: false });
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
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
