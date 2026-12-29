import {
  geometryVertexCount,
  sameVertices,
  shellRingToVertices,
  validateVertices,
  verticesToPolygon,
} from './polygon-drawing';

const lagosTriangle = [
  { lat: 6.5, lng: 3.37 },
  { lat: 6.52, lng: 3.4 },
  { lat: 6.48, lng: 3.42 },
];

describe('verticesToPolygon', () => {
  it('writes longitude first and closes the ring', () => {
    expect(verticesToPolygon(lagosTriangle)).toEqual({
      type: 'Polygon',
      coordinates: [
        [
          [3.37, 6.5],
          [3.4, 6.52],
          [3.42, 6.48],
          [3.37, 6.5],
        ],
      ],
    });
  });
});

describe('validateVertices', () => {
  it('accepts three distinct vertices', () => {
    expect(validateVertices(lagosTriangle)).toBeNull();
  });

  it('rejects fewer than three distinct vertices', () => {
    expect(validateVertices(lagosTriangle.slice(0, 2))).toContain('at least three');
    expect(validateVertices([lagosTriangle[0]!, lagosTriangle[1]!, lagosTriangle[0]!])).toContain(
      'repeats the first',
    );
  });

  it('rejects consecutive duplicates', () => {
    expect(validateVertices([lagosTriangle[0]!, lagosTriangle[0]!, lagosTriangle[1]!])).toContain(
      'duplicate',
    );
  });

  it('rejects out-of-range coordinates', () => {
    expect(validateVertices([{ lat: 91, lng: 3 }, ...lagosTriangle.slice(1)])).toContain(
      'Latitude',
    );
    expect(validateVertices([{ lat: 6, lng: 181 }, ...lagosTriangle.slice(1)])).toContain(
      'Longitude',
    );
  });
});

describe('shellRingToVertices', () => {
  it('drops the closing duplicate and swaps back to latitude first', () => {
    const geometry = verticesToPolygon(lagosTriangle);
    expect(shellRingToVertices(geometry)).toEqual(lagosTriangle);
  });

  it('keeps an unclosed ring as stored', () => {
    expect(
      shellRingToVertices({
        type: 'Polygon',
        coordinates: [
          [
            [3.37, 6.5],
            [3.4, 6.52],
            [3.42, 6.48],
          ],
        ],
      }),
    ).toEqual(lagosTriangle);
  });
});

describe('geometryVertexCount and sameVertices', () => {
  it('counts shell and hole vertices without closing duplicates', () => {
    expect(
      geometryVertexCount({
        type: 'Polygon',
        coordinates: [
          [
            [3.3, 6.4],
            [3.5, 6.4],
            [3.5, 6.6],
            [3.3, 6.6],
            [3.3, 6.4],
          ],
          [
            [3.38, 6.48],
            [3.42, 6.48],
            [3.42, 6.52],
            [3.38, 6.48],
          ],
        ],
      }),
    ).toBe(7);
  });

  it('compares vertex lists in order', () => {
    expect(sameVertices(lagosTriangle, [...lagosTriangle])).toBe(true);
    expect(sameVertices(lagosTriangle, [...lagosTriangle].reverse())).toBe(false);
  });
});
