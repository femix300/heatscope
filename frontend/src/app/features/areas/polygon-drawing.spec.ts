import {
  geometryVertexCount,
  holeRingsToVertices,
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

  it('rejects a bowtie whose opposite edges cross', () => {
    expect(
      validateVertices([
        { lat: 6.4, lng: 3.3 },
        { lat: 6.6, lng: 3.5 },
        { lat: 6.4, lng: 3.5 },
        { lat: 6.6, lng: 3.3 },
      ]),
    ).toContain('crosses or touches itself');
  });

  it('rejects a vertex repeated later in the ring', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 4 },
        { lat: 2, lng: 2 },
        { lat: 4, lng: 4 },
        { lat: 4, lng: 0 },
        { lat: 2, lng: 2 },
      ]),
    ).toContain('crosses or touches itself');
  });

  it('rejects a vertex lying on a non-adjacent edge', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 4 },
        { lat: 4, lng: 4 },
        { lat: 4, lng: 0 },
        { lat: 0, lng: 2 },
      ]),
    ).toContain('crosses or touches itself');
  });

  it('rejects a spike that doubles back along the previous edge', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 4 },
        { lat: 4, lng: 4 },
        { lat: 2, lng: 2 },
        { lat: 3, lng: 3 },
        { lat: 4, lng: 0 },
      ]),
    ).toContain('crosses or touches itself');
  });

  it('rejects collinear vertices with zero area', () => {
    expect(
      validateVertices([
        { lat: 6.4, lng: 3.3 },
        { lat: 6.5, lng: 3.4 },
        { lat: 6.6, lng: 3.5 },
      ]),
    ).toContain('crosses or touches itself');
    expect(
      validateVertices([
        { lat: 6.4, lng: 3.3 },
        { lat: 6.4, lng: 3.4 },
        { lat: 6.4, lng: 3.5 },
        { lat: 6.4, lng: 3.6 },
      ]),
    ).toContain('crosses or touches itself');
  });

  it('accepts a concave ring', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 4 },
        { lat: 4, lng: 4 },
        { lat: 2, lng: 2 },
        { lat: 4, lng: 0 },
      ]),
    ).toBeNull();
  });

  it('accepts a collinear vertex continuing along an edge', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 2 },
        { lat: 0, lng: 4 },
        { lat: 4, lng: 4 },
        { lat: 4, lng: 0 },
      ]),
    ).toBeNull();
  });

  it('accepts a vertex close to, but not on, another edge', () => {
    expect(
      validateVertices([
        { lat: 0, lng: 0 },
        { lat: 0, lng: 4 },
        { lat: 4, lng: 4 },
        { lat: 4, lng: 0 },
        { lat: 2, lng: 0.001 },
      ]),
    ).toBeNull();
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

describe('holeRingsToVertices', () => {
  it('returns each hole ring without its closing duplicate', () => {
    expect(
      holeRingsToVertices({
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
          [
            [3.44, 6.54],
            [3.46, 6.54],
            [3.46, 6.56],
            [3.44, 6.54],
          ],
        ],
      }),
    ).toEqual([
      [
        { lat: 6.48, lng: 3.38 },
        { lat: 6.48, lng: 3.42 },
        { lat: 6.52, lng: 3.42 },
      ],
      [
        { lat: 6.54, lng: 3.44 },
        { lat: 6.54, lng: 3.46 },
        { lat: 6.56, lng: 3.46 },
      ],
    ]);
  });

  it('returns no holes for a single-ring geometry', () => {
    expect(holeRingsToVertices(verticesToPolygon(lagosTriangle))).toEqual([]);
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
