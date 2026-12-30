import { loadLeaflet } from './leaflet';

const leaflet = vi.hoisted(() => ({
  map: vi.fn(),
  tileLayer: vi.fn(),
  geoJSON: vi.fn(),
}));

vi.mock('leaflet', () => ({
  default: leaflet,
}));

describe('loadLeaflet', () => {
  it('unwraps the UMD default export', async () => {
    await expect(loadLeaflet()).resolves.toBe(leaflet);
  });
});
