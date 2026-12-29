import type { PolygonGeometry } from '../../api/generated/types.gen';

export interface LatLngVertex {
  lat: number;
  lng: number;
}

export function validateVertices(vertices: readonly LatLngVertex[]): string | null {
  for (const vertex of vertices) {
    if (!Number.isFinite(vertex.lat) || vertex.lat < -90 || vertex.lat > 90) {
      return 'Latitude must be between -90 and 90.';
    }
    if (!Number.isFinite(vertex.lng) || vertex.lng < -180 || vertex.lng > 180) {
      return 'Longitude must be between -180 and 180.';
    }
  }
  for (let index = 1; index < vertices.length; index += 1) {
    const previous = vertices[index - 1];
    const current = vertices[index];
    if (previous && current && sameVertex(previous, current)) {
      return 'Remove the duplicate vertex: consecutive vertices must differ.';
    }
  }
  const first = vertices[0];
  const last = vertices[vertices.length - 1];
  if (vertices.length > 1 && first && last && sameVertex(first, last)) {
    return 'The last vertex repeats the first. The ring is closed for you, so remove it.';
  }
  const distinct = new Set(vertices.map((vertex) => `${vertex.lat},${vertex.lng}`));
  if (distinct.size < 3) {
    return 'Add at least three distinct vertices to form a polygon.';
  }
  return null;
}

export function verticesToPolygon(vertices: readonly LatLngVertex[]): PolygonGeometry {
  const first = vertices[0];
  if (!first) {
    throw new Error('A polygon needs at least one vertex to close its ring.');
  }
  // GeoJSON positions are longitude first; Leaflet works latitude first.
  const ring: Array<[number, number]> = vertices.map((vertex) => [vertex.lng, vertex.lat]);
  ring.push([first.lng, first.lat]);
  return { type: 'Polygon', coordinates: [ring] };
}

export function shellRingToVertices(geometry: PolygonGeometry): LatLngVertex[] {
  const shell = geometry.coordinates[0] ?? [];
  const vertices = shell.map(([lng, lat]) => ({ lat, lng }));
  const first = vertices[0];
  const last = vertices[vertices.length - 1];
  if (vertices.length > 1 && first && last && sameVertex(first, last)) {
    vertices.pop();
  }
  return vertices;
}

export function geometryVertexCount(geometry: PolygonGeometry): number {
  return geometry.coordinates.reduce((total, ring) => {
    const first = ring[0];
    const last = ring[ring.length - 1];
    const closed = ring.length > 1 && first && last && first[0] === last[0] && first[1] === last[1];
    return total + ring.length - (closed ? 1 : 0);
  }, 0);
}

export function sameVertices(
  left: readonly LatLngVertex[],
  right: readonly LatLngVertex[],
): boolean {
  return (
    left.length === right.length &&
    left.every((vertex, index) => {
      const other = right[index];
      return other !== undefined && sameVertex(vertex, other);
    })
  );
}

export function sameVertex(left: LatLngVertex, right: LatLngVertex): boolean {
  return left.lat === right.lat && left.lng === right.lng;
}
