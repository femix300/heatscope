export type Leaflet = typeof import('leaflet');

export async function loadLeaflet(): Promise<Leaflet> {
  // Leaflet is a UMD package, so bundlers expose its API on the module
  // default rather than as named exports. Area and heatmap rendering must
  // unwrap it the same way or one map works while the other silently falls
  // back to its error state.
  const leafletModule = await import('leaflet');
  const withDefault = leafletModule as { default?: Leaflet };
  return withDefault.default ?? leafletModule;
}
