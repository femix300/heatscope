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
  if (ringSelfIntersects(vertices)) {
    return 'The polygon crosses or touches itself. Move the vertices so the boundary forms a single simple ring.';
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
  return ringToVertices(geometry.coordinates[0] ?? []);
}

export function holeRingsToVertices(geometry: PolygonGeometry): LatLngVertex[][] {
  return geometry.coordinates.slice(1).map((ring) => ringToVertices(ring));
}

function ringToVertices(ring: ReadonlyArray<readonly [number, number]>): LatLngVertex[] {
  const vertices = ring.map(([lng, lat]) => ({ lat, lng }));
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

// Orientation cross products within this fraction of the segment lengths
// count as collinear, so typed coordinates that are collinear on paper are
// not missed through floating-point rounding, while genuinely simple rings
// (whose vertices sit far further than this from every edge) pass.
const COLLINEAR_TOLERANCE = 1e-9;
const ON_SEGMENT_EPSILON = 1e-12;

// Planar check in longitude/latitude space, matching how the backend
// validates the ring. The backend stays the authority; this only fails
// earlier, before a round trip.
function ringSelfIntersects(vertices: readonly LatLngVertex[]): boolean {
  const count = vertices.length;
  for (let first = 0; first < count; first += 1) {
    const a = vertices[first];
    const b = vertices[(first + 1) % count];
    if (!a || !b) {
      continue;
    }
    for (let second = first + 1; second < count; second += 1) {
      const c = vertices[second];
      const d = vertices[(second + 1) % count];
      if (!c || !d) {
        continue;
      }
      const adjacent = second === first + 1 || (first === 0 && second === count - 1);
      if (adjacent ? adjacentSegmentsOverlap(a, b, c, d) : segmentsIntersect(a, b, c, d)) {
        return true;
      }
    }
  }
  return false;
}

// Adjacent segments share one endpoint by construction. They only make the
// ring invalid when they overlap beyond it: a spike that doubles back along
// itself, including landing exactly on the previous vertex. Continuing in a
// straight line through a collinear vertex stays valid.
function adjacentSegmentsOverlap(
  a: LatLngVertex,
  b: LatLngVertex,
  c: LatLngVertex,
  d: LatLngVertex,
): boolean {
  const shared = sameVertex(b, c) ? b : a;
  const firstOther = sameVertex(b, c) ? a : b;
  const secondOther = sameVertex(b, c) ? d : c;
  if (sameVertex(firstOther, secondOther)) {
    return true;
  }
  if (orientation(shared, firstOther, secondOther) !== 0) {
    return false;
  }
  // Collinear with the shared vertex: overlap only when both other endpoints
  // lie on the same side of it.
  const dot =
    (firstOther.lng - shared.lng) * (secondOther.lng - shared.lng) +
    (firstOther.lat - shared.lat) * (secondOther.lat - shared.lat);
  return dot > 0;
}

function segmentsIntersect(
  a: LatLngVertex,
  b: LatLngVertex,
  c: LatLngVertex,
  d: LatLngVertex,
): boolean {
  const firstSide = orientation(a, b, c);
  const secondSide = orientation(a, b, d);
  const thirdSide = orientation(c, d, a);
  const fourthSide = orientation(c, d, b);
  if (firstSide !== secondSide && thirdSide !== fourthSide) {
    return true;
  }
  // Touching counts: a vertex on the other segment, which also covers
  // collinear overlaps and repeated non-consecutive vertices.
  return (
    (firstSide === 0 && onSegment(a, c, b)) ||
    (secondSide === 0 && onSegment(a, d, b)) ||
    (thirdSide === 0 && onSegment(c, a, d)) ||
    (fourthSide === 0 && onSegment(c, b, d))
  );
}

function orientation(a: LatLngVertex, b: LatLngVertex, c: LatLngVertex): number {
  const cross = (b.lng - a.lng) * (c.lat - a.lat) - (b.lat - a.lat) * (c.lng - a.lng);
  const scale = Math.hypot(b.lng - a.lng, b.lat - a.lat) * Math.hypot(c.lng - a.lng, c.lat - a.lat);
  if (Math.abs(cross) <= COLLINEAR_TOLERANCE * scale) {
    return 0;
  }
  return cross > 0 ? 1 : -1;
}

function onSegment(a: LatLngVertex, point: LatLngVertex, b: LatLngVertex): boolean {
  return (
    point.lng >= Math.min(a.lng, b.lng) - ON_SEGMENT_EPSILON &&
    point.lng <= Math.max(a.lng, b.lng) + ON_SEGMENT_EPSILON &&
    point.lat >= Math.min(a.lat, b.lat) - ON_SEGMENT_EPSILON &&
    point.lat <= Math.max(a.lat, b.lat) + ON_SEGMENT_EPSILON
  );
}
