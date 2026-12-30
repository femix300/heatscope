import type { AreaResponse } from '../../api/generated/types.gen';
import { AreaMapService } from './area-map.service';

const leaflet = vi.hoisted(() => {
  const layer = { addTo: vi.fn(), clearLayers: vi.fn() };
  layer.addTo.mockReturnValue(layer);
  const map = {
    setView: vi.fn(),
    on: vi.fn(),
    off: vi.fn(),
    remove: vi.fn(),
    fitBounds: vi.fn(),
  };
  map.setView.mockReturnValue(map);
  const polygonLayer = { addTo: vi.fn(), bindTooltip: vi.fn() };
  polygonLayer.addTo.mockReturnValue(polygonLayer);
  const shapeLayer = { addTo: vi.fn() };
  shapeLayer.addTo.mockReturnValue(shapeLayer);
  return {
    layer,
    map,
    polygonLayer,
    mapFactory: vi.fn(() => map),
    tileLayer: vi.fn(() => ({ addTo: vi.fn() })),
    layerGroup: vi.fn(() => layer),
    polygon: vi.fn(() => polygonLayer),
    polyline: vi.fn(() => shapeLayer),
    circleMarker: vi.fn(() => shapeLayer),
    latLngBounds: vi.fn((points: unknown) => points),
  };
});

vi.mock('leaflet', () => ({
  default: {
    map: leaflet.mapFactory,
    tileLayer: leaflet.tileLayer,
    layerGroup: leaflet.layerGroup,
    polygon: leaflet.polygon,
    polyline: leaflet.polyline,
    circleMarker: leaflet.circleMarker,
    latLngBounds: leaflet.latLngBounds,
  },
}));

const shell = [
  { lat: 6.4, lng: 3.3 },
  { lat: 6.4, lng: 3.5 },
  { lat: 6.6, lng: 3.5 },
  { lat: 6.6, lng: 3.3 },
];
const hole = [
  { lat: 6.48, lng: 3.38 },
  { lat: 6.48, lng: 3.42 },
  { lat: 6.52, lng: 3.42 },
];

describe('AreaMapService drawing map', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('draws stored holes as cut-out rings inside the shell', async () => {
    const service = new AreaMapService();
    const handle = await service.createDrawing(document.createElement('div'), {
      onVertex: vi.fn(),
      onHover: vi.fn(),
    });

    handle.setVertices(shell, true, [hole]);

    expect(leaflet.polygon).toHaveBeenCalledWith(
      [
        [
          [6.4, 3.3],
          [6.4, 3.5],
          [6.6, 3.5],
          [6.6, 3.3],
        ],
        [
          [6.48, 3.38],
          [6.48, 3.42],
          [6.52, 3.42],
        ],
      ],
      expect.objectContaining({ dashArray: undefined }),
    );
  });

  it('draws a single dashed ring while drawing without holes', async () => {
    const service = new AreaMapService();
    const handle = await service.createDrawing(document.createElement('div'), {
      onVertex: vi.fn(),
      onHover: vi.fn(),
    });

    handle.setVertices(shell, false);

    expect(leaflet.polygon).toHaveBeenCalledWith(
      [
        [
          [6.4, 3.3],
          [6.4, 3.5],
          [6.6, 3.5],
          [6.6, 3.3],
        ],
      ],
      expect.objectContaining({ dashArray: '6 4' }),
    );
  });

  it('does not draw holes before the shell can form a polygon', async () => {
    const service = new AreaMapService();
    const handle = await service.createDrawing(document.createElement('div'), {
      onVertex: vi.fn(),
      onHover: vi.fn(),
    });

    handle.setVertices(shell.slice(0, 2), false, [hole]);

    expect(leaflet.polygon).not.toHaveBeenCalled();
    expect(leaflet.polyline).toHaveBeenCalled();
  });

  it('ignores updates after removal and removes only once', async () => {
    const service = new AreaMapService();
    const handle = await service.createDrawing(document.createElement('div'), {
      onVertex: vi.fn(),
      onHover: vi.fn(),
    });

    handle.remove();
    handle.remove();
    handle.setVertices(shell, true, [hole]);

    expect(leaflet.map.remove).toHaveBeenCalledTimes(1);
    expect(leaflet.polygon).not.toHaveBeenCalled();
  });
});

describe('AreaMapService preview map', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('draws every ring of a stored geometry, holes included', async () => {
    const service = new AreaMapService();
    const handle = await service.createPreview(document.createElement('div'));
    const area: AreaResponse = {
      id: 'area-1',
      name: 'Ikeja GRA',
      areaKm2: 12.35,
      createdAt: '2026-12-20T10:00:00Z',
      updatedAt: '2026-12-21T10:00:00Z',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [3.3, 6.4],
            [3.5, 6.4],
            [3.5, 6.6],
            [3.3, 6.4],
          ],
          [
            [3.38, 6.48],
            [3.42, 6.48],
            [3.42, 6.52],
            [3.38, 6.48],
          ],
        ],
      },
    };

    handle.setAreas([area]);

    expect(leaflet.polygon).toHaveBeenCalledWith(
      [
        [
          [6.4, 3.3],
          [6.4, 3.5],
          [6.6, 3.5],
          [6.4, 3.3],
        ],
        [
          [6.48, 3.38],
          [6.48, 3.42],
          [6.52, 3.42],
          [6.48, 3.38],
        ],
      ],
      expect.anything(),
    );
  });
});
