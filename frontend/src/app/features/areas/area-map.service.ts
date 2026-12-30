import { Injectable } from '@angular/core';

import type { AreaResponse } from '../../api/generated/types.gen';
import type { LatLngVertex } from './polygon-drawing';

export interface PreviewMapHandle {
  setAreas(areas: readonly AreaResponse[]): void;
  remove(): void;
}

export interface DrawingMapHandlers {
  onVertex(vertex: LatLngVertex): void;
  onHover(vertex: LatLngVertex | null): void;
}

export interface DrawingMapHandle {
  // Holes are the stored geometry's inner rings, drawn as cut-outs while the
  // shell is untouched. The caller stops passing them once the vertices
  // change, because saving then replaces the geometry with a single ring.
  setVertices(
    vertices: readonly LatLngVertex[],
    finished: boolean,
    holes?: ReadonlyArray<readonly LatLngVertex[]>,
  ): void;
  fitToVertices(vertices: readonly LatLngVertex[]): void;
  remove(): void;
}

type Leaflet = typeof import('leaflet');

const LAGOS: [number, number] = [6.5244, 3.3792];
const OSM_TILE_URL = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
const OSM_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const POLYGON_STYLE = { color: '#0f766e', weight: 2, fillColor: '#0f766e', fillOpacity: 0.18 };

@Injectable({ providedIn: 'root' })
export class AreaMapService {
  async createPreview(element: HTMLElement): Promise<PreviewMapHandle> {
    const L = await loadLeaflet();
    const map = createBaseMap(L, element);
    const layer = L.layerGroup().addTo(map);
    let removed = false;

    return {
      setAreas(areas) {
        if (removed) {
          return;
        }
        layer.clearLayers();
        const points: Array<[number, number]> = [];
        for (const area of areas) {
          const rings = area.geometry.coordinates.map((ring) =>
            ring.map(([lng, lat]): [number, number] => [lat, lng]),
          );
          for (const ring of rings) {
            points.push(...ring);
          }
          const polygon = L.polygon(rings, POLYGON_STYLE).addTo(layer);
          const label = document.createElement('span');
          label.textContent = area.name;
          polygon.bindTooltip(label);
        }
        if (points.length > 0) {
          map.fitBounds(L.latLngBounds(points), { padding: [24, 24], maxZoom: 15 });
        } else {
          map.setView(LAGOS, 11);
        }
      },
      remove() {
        if (!removed) {
          removed = true;
          map.off();
          map.remove();
        }
      },
    };
  }

  async createDrawing(
    element: HTMLElement,
    handlers: DrawingMapHandlers,
  ): Promise<DrawingMapHandle> {
    const L = await loadLeaflet();
    const map = createBaseMap(L, element);
    const layer = L.layerGroup().addTo(map);
    let removed = false;

    map.on('click', (event) => {
      handlers.onVertex({ lat: event.latlng.lat, lng: event.latlng.lng });
    });
    map.on('mousemove', (event) => {
      handlers.onHover({ lat: event.latlng.lat, lng: event.latlng.lng });
    });
    map.on('mouseout', () => handlers.onHover(null));

    return {
      setVertices(vertices, finished, holes = []) {
        if (removed) {
          return;
        }
        layer.clearLayers();
        const points = vertices.map((vertex): [number, number] => [vertex.lat, vertex.lng]);
        if (points.length >= 3) {
          const rings = [
            points,
            ...holes
              .filter((hole) => hole.length >= 3)
              .map((hole) => hole.map((vertex): [number, number] => [vertex.lat, vertex.lng])),
          ];
          L.polygon(rings, {
            ...POLYGON_STYLE,
            dashArray: finished ? undefined : '6 4',
          }).addTo(layer);
        } else if (points.length === 2) {
          L.polyline(points, { color: POLYGON_STYLE.color, weight: 2 }).addTo(layer);
        }
        for (const point of points) {
          L.circleMarker(point, {
            radius: 5,
            color: '#ffffff',
            weight: 2,
            fillColor: POLYGON_STYLE.color,
            fillOpacity: 1,
          }).addTo(layer);
        }
      },
      fitToVertices(vertices) {
        if (removed || vertices.length === 0) {
          return;
        }
        const points = vertices.map((vertex): [number, number] => [vertex.lat, vertex.lng]);
        map.fitBounds(L.latLngBounds(points), { padding: [32, 32], maxZoom: 15 });
      },
      remove() {
        if (!removed) {
          removed = true;
          map.off();
          map.remove();
        }
      },
    };
  }
}

async function loadLeaflet(): Promise<Leaflet> {
  // Dynamic import keeps Leaflet out of unit tests, which stub this service.
  const leafletModule = await import('leaflet');
  const withDefault = leafletModule as { default?: Leaflet };
  return withDefault.default ?? leafletModule;
}

function createBaseMap(L: Leaflet, element: HTMLElement): ReturnType<Leaflet['map']> {
  const map = L.map(element, { scrollWheelZoom: true }).setView(LAGOS, 11);
  L.tileLayer(OSM_TILE_URL, { attribution: OSM_ATTRIBUTION, maxZoom: 19 }).addTo(map);
  return map;
}
