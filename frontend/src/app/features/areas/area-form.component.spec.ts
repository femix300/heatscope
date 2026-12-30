import { TestBed, type ComponentFixture } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { Subject, of, throwError, type Observable } from 'rxjs';

import type { AreaResponse } from '../../api/generated/types.gen';
import { AreasApiService } from '../../core/api/areas-api.service';
import { AreaFormComponent } from './area-form.component';
import { AreaMapService, type DrawingMapHandle, type DrawingMapHandlers } from './area-map.service';
import type { LatLngVertex } from './polygon-drawing';

const storedArea: AreaResponse = {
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
  },
};

const lekkiArea: AreaResponse = {
  id: 'area-2',
  name: 'Lekki',
  areaKm2: 8.1,
  createdAt: '2026-12-20T10:00:00Z',
  updatedAt: '2026-12-21T10:00:00Z',
  geometry: {
    type: 'Polygon',
    coordinates: [
      [
        [3.45, 6.42],
        [3.55, 6.42],
        [3.55, 6.52],
        [3.45, 6.52],
        [3.45, 6.42],
      ],
    ],
  },
};

interface MapHandleMock {
  setVertices: ReturnType<typeof vi.fn<DrawingMapHandle['setVertices']>>;
  fitToVertices: ReturnType<typeof vi.fn<DrawingMapHandle['fitToVertices']>>;
  remove: ReturnType<typeof vi.fn<DrawingMapHandle['remove']>>;
}

type CreateDrawingImpl = (
  element: HTMLElement,
  handlers: DrawingMapHandlers,
  handle: MapHandleMock,
  callIndex: number,
) => Promise<DrawingMapHandle>;

describe('AreaFormComponent', () => {
  let fixture: ComponentFixture<AreaFormComponent>;
  let handlers: DrawingMapHandlers | null;
  let mapHandles: MapHandleMock[];
  let mapElements: HTMLElement[];

  async function setup(
    api: Partial<AreasApiService>,
    areaId?: string,
    createDrawingImpl?: CreateDrawingImpl,
  ): Promise<HTMLElement> {
    handlers = null;
    mapHandles = [];
    mapElements = [];
    await TestBed.configureTestingModule({
      imports: [AreaFormComponent],
      providers: [
        provideRouter([]),
        { provide: AreasApiService, useValue: api },
        {
          provide: AreaMapService,
          useValue: {
            createDrawing: vi.fn((element: HTMLElement, drawingHandlers: DrawingMapHandlers) => {
              handlers = drawingHandlers;
              const handle: MapHandleMock = {
                setVertices: vi.fn(),
                fitToVertices: vi.fn(),
                remove: vi.fn(),
              };
              const callIndex = mapHandles.length;
              mapHandles.push(handle);
              mapElements.push(element);
              return createDrawingImpl
                ? createDrawingImpl(element, drawingHandlers, handle, callIndex)
                : Promise.resolve(handle);
            }),
          },
        },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(AreaFormComponent);
    if (areaId !== undefined) {
      fixture.componentRef.setInput('areaId', areaId);
    }
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  async function flushMapCreation(): Promise<void> {
    await Promise.resolve();
    await Promise.resolve();
    fixture.detectChanges();
  }

  function button(element: HTMLElement, label: string): HTMLButtonElement {
    const found = [...element.querySelectorAll('button')].find(
      (candidate) => candidate.textContent?.trim() === label,
    );
    if (!found) {
      throw new Error(`Button "${label}" not rendered`);
    }
    return found;
  }

  function setName(element: HTMLElement, value: string): void {
    const input = element.querySelector<HTMLInputElement>('#area-name');
    if (!input) {
      throw new Error('Name input not rendered');
    }
    input.value = value;
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
  }

  function clickVertices(vertices: LatLngVertex[]): void {
    if (!handlers) {
      throw new Error('Drawing handlers were not registered');
    }
    for (const vertex of vertices) {
      handlers.onVertex(vertex);
    }
    fixture.detectChanges();
  }

  function submit(element: HTMLElement): void {
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
  }

  it('blocks submission without a name and with too few vertices', async () => {
    const create = vi.fn();
    const element = await setup({ create });

    submit(element);
    expect(element.textContent).toContain('Give the area a name.');
    expect(create).not.toHaveBeenCalled();

    setName(element, '  Ikeja GRA  ');
    clickVertices([
      { lat: 6.5, lng: 3.37 },
      { lat: 6.52, lng: 3.4 },
    ]);
    submit(element);
    expect(element.textContent).toContain('at least three distinct vertices');
    expect(create).not.toHaveBeenCalled();
  });

  it('creates an area from clicked vertices as a closed longitude-first ring', async () => {
    const create = vi.fn().mockReturnValue(of(storedArea));
    const element = await setup({ create });
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    setName(element, '  Ikeja GRA  ');
    clickVertices([
      { lat: 6.5, lng: 3.37 },
      { lat: 6.52, lng: 3.4 },
      { lat: 6.48, lng: 3.42 },
    ]);
    expect(element.textContent).toContain('3 vertices placed');
    submit(element);

    expect(create).toHaveBeenCalledWith({
      name: 'Ikeja GRA',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [3.37, 6.5],
            [3.4, 6.52],
            [3.42, 6.48],
            [3.37, 6.5],
          ],
        ],
      },
    });
    expect(navigate).toHaveBeenCalledWith(['/areas'], { queryParams: { notice: 'created' } });
  });

  it('patches only the name when editing without touching geometry with holes', async () => {
    const update = vi.fn().mockReturnValue(of(storedArea));
    const element = await setup({ get: vi.fn().mockReturnValue(of(storedArea)), update }, 'area-1');
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    expect(element.textContent).toContain('stored geometry has holes');
    expect(element.textContent).toContain('4 vertices');
    setName(element, 'Ikeja GRA North');
    submit(element);

    expect(update).toHaveBeenCalledWith('area-1', { name: 'Ikeja GRA North' });
  });

  it('sends a replacement single-ring polygon after vertices change', async () => {
    const update = vi.fn().mockReturnValue(of(storedArea));
    const element = await setup({ get: vi.fn().mockReturnValue(of(storedArea)), update }, 'area-1');
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    const undo = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Undo vertex',
    );
    undo?.click();
    fixture.detectChanges();
    expect(element.textContent).toContain('holes are dropped');
    submit(element);

    expect(update).toHaveBeenCalledWith('area-1', {
      name: 'Ikeja GRA',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [3.3, 6.4],
            [3.5, 6.4],
            [3.5, 6.6],
            [3.3, 6.4],
          ],
        ],
      },
    });
  });

  it('draws stored holes as cut-outs and stops once vertices change', async () => {
    const element = await setup({ get: vi.fn().mockReturnValue(of(storedArea)) }, 'area-1');
    await flushMapCreation();

    const handle = mapHandles[mapHandles.length - 1];
    expect(handle?.setVertices).toHaveBeenLastCalledWith(
      [
        { lat: 6.4, lng: 3.3 },
        { lat: 6.4, lng: 3.5 },
        { lat: 6.6, lng: 3.5 },
        { lat: 6.6, lng: 3.3 },
      ],
      true,
      [
        [
          { lat: 6.48, lng: 3.38 },
          { lat: 6.48, lng: 3.42 },
          { lat: 6.52, lng: 3.42 },
        ],
      ],
    );
    expect(element.textContent).toContain('drawn as cut-outs on the map');
    expect(element.textContent).toContain('holes are preserved');

    button(element, 'Undo vertex').click();
    fixture.detectChanges();

    expect(handle?.setVertices).toHaveBeenLastCalledWith(expect.anything(), false, []);
    expect(element.textContent).toContain('holes are no longer drawn');
    expect(element.textContent).toContain('holes are dropped');
  });

  it('recreates the map in the new container on edit-to-edit navigation', async () => {
    const loads = new Map<string, Subject<AreaResponse>>();
    const get = vi.fn((id: string): Observable<AreaResponse> => {
      const subject = new Subject<AreaResponse>();
      loads.set(id, subject);
      return subject.asObservable();
    });
    const element = await setup({ get }, 'area-1');
    loads.get('area-1')?.next(storedArea);
    loads.get('area-1')?.complete();
    fixture.detectChanges();
    await flushMapCreation();

    const firstContainer = element.querySelector('.area-map');
    const firstHandle = mapHandles[mapHandles.length - 1];
    expect(firstContainer).not.toBeNull();
    expect(mapElements[mapElements.length - 1]).toBe(firstContainer);
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Ikeja GRA');

    fixture.componentRef.setInput('areaId', 'area-2');
    fixture.detectChanges();
    expect(element.textContent).toContain('Loading area');
    expect(firstHandle?.remove).toHaveBeenCalled();

    loads.get('area-2')?.next(lekkiArea);
    loads.get('area-2')?.complete();
    fixture.detectChanges();
    await flushMapCreation();

    const secondContainer = element.querySelector('.area-map');
    expect(secondContainer).not.toBeNull();
    expect(secondContainer).not.toBe(firstContainer);
    expect(mapElements[mapElements.length - 1]).toBe(secondContainer);
    const secondHandle = mapHandles[mapHandles.length - 1];
    expect(secondHandle).not.toBe(firstHandle);
    expect(secondHandle?.remove).not.toHaveBeenCalled();
    expect(secondHandle?.fitToVertices).toHaveBeenCalledWith([
      { lat: 6.42, lng: 3.45 },
      { lat: 6.42, lng: 3.55 },
      { lat: 6.52, lng: 3.55 },
      { lat: 6.52, lng: 3.45 },
    ]);
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Lekki');
  });

  it('recreates the map in a live container after Retry', async () => {
    let calls = 0;
    const get = vi.fn((): Observable<AreaResponse> => {
      calls += 1;
      return calls === 1 ? throwError(() => new Error('down')) : of(storedArea);
    });
    const element = await setup({ get }, 'area-1');
    await flushMapCreation();
    expect(element.textContent).toContain('Could not load this area');
    expect(element.querySelector('.area-map')).toBeNull();
    const elementsBeforeRetry = [...mapElements];
    const handlesBeforeRetry = [...mapHandles];

    button(element, 'Retry').click();
    fixture.detectChanges();
    await flushMapCreation();

    const container = element.querySelector('.area-map');
    expect(container).not.toBeNull();
    expect(mapElements[mapElements.length - 1]).toBe(container);
    expect(elementsBeforeRetry).not.toContain(container);
    for (const handle of handlesBeforeRetry) {
      expect(handle.remove).toHaveBeenCalled();
    }
    expect(mapHandles[mapHandles.length - 1]?.remove).not.toHaveBeenCalled();
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Ikeja GRA');
  });

  it('ignores a slow earlier load landing after the current area', async () => {
    const loads = new Map<string, Subject<AreaResponse>>();
    const get = vi.fn((id: string): Observable<AreaResponse> => {
      const subject = new Subject<AreaResponse>();
      loads.set(id, subject);
      return subject.asObservable();
    });
    const update = vi.fn().mockReturnValue(of(lekkiArea));
    const element = await setup({ get, update }, 'area-1');
    vi.spyOn(TestBed.inject(Router), 'navigate').mockResolvedValue(true);

    fixture.componentRef.setInput('areaId', 'area-2');
    fixture.detectChanges();
    loads.get('area-2')?.next(lekkiArea);
    loads.get('area-2')?.complete();
    fixture.detectChanges();
    await flushMapCreation();
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Lekki');
    expect(element.textContent).not.toContain('Loading area');

    // The superseded request for area-1 finally lands; it must not touch
    // the form now showing area-2.
    loads.get('area-1')?.next(storedArea);
    loads.get('area-1')?.complete();
    fixture.detectChanges();
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Lekki');
    expect(element.textContent).toContain('4 vertices');
    expect(element.textContent).not.toContain('stored geometry has holes');

    submit(element);
    expect(update).toHaveBeenCalledWith('area-2', { name: 'Lekki' });
  });

  it('ignores a slow earlier load error landing after the current area', async () => {
    const loads = new Map<string, Subject<AreaResponse>>();
    const get = vi.fn((id: string): Observable<AreaResponse> => {
      const subject = new Subject<AreaResponse>();
      loads.set(id, subject);
      return subject.asObservable();
    });
    const element = await setup({ get }, 'area-1');

    fixture.componentRef.setInput('areaId', 'area-2');
    fixture.detectChanges();
    loads.get('area-2')?.next(lekkiArea);
    loads.get('area-2')?.complete();
    fixture.detectChanges();
    await flushMapCreation();

    loads.get('area-1')?.error(new Error('down'));
    fixture.detectChanges();
    expect(element.textContent).not.toContain('Could not load this area');
    expect(element.querySelector<HTMLInputElement>('#area-name')?.value).toBe('Lekki');
  });

  it('discards a map whose creation resolves after its container was replaced', async () => {
    const pendingFirst: { resolve: ((handle: DrawingMapHandle) => void) | null } = {
      resolve: null,
    };
    const load = new Subject<AreaResponse>();
    const element = await setup(
      { get: vi.fn().mockReturnValue(load.asObservable()) },
      undefined,
      (_element, _handlers, handle, callIndex) =>
        callIndex === 0
          ? new Promise<DrawingMapHandle>((resolve) => {
              pendingFirst.resolve = resolve;
            })
          : Promise.resolve(handle),
    );
    const firstHandle = mapHandles[0];
    expect(element.querySelector('.area-map')).toBe(mapElements[0]);

    // Switching to edit replaces the form with the loading branch, which
    // destroys the container the pending creation belongs to.
    fixture.componentRef.setInput('areaId', 'area-1');
    fixture.detectChanges();
    expect(element.textContent).toContain('Loading area');
    expect(element.querySelector('.area-map')).toBeNull();

    if (!pendingFirst.resolve || !firstHandle) {
      throw new Error('First map creation was not pending');
    }
    pendingFirst.resolve(firstHandle);
    await flushMapCreation();
    expect(firstHandle.remove).toHaveBeenCalled();
    expect(firstHandle.setVertices).not.toHaveBeenCalled();

    load.next(storedArea);
    load.complete();
    fixture.detectChanges();
    await flushMapCreation();

    const container = element.querySelector('.area-map');
    expect(mapElements[mapElements.length - 1]).toBe(container);
    const liveHandle = mapHandles[mapHandles.length - 1];
    expect(liveHandle).not.toBe(firstHandle);
    expect(liveHandle?.remove).not.toHaveBeenCalled();
    expect(liveHandle?.setVertices).toHaveBeenCalled();
  });

  it('discards a map whose creation resolves after destroy', async () => {
    const pendingCreation: { resolve: ((handle: DrawingMapHandle) => void) | null } = {
      resolve: null,
    };
    await setup(
      {},
      undefined,
      () =>
        new Promise<DrawingMapHandle>((resolve) => {
          pendingCreation.resolve = resolve;
        }),
    );
    const handle = mapHandles[0];
    if (!pendingCreation.resolve || !handle) {
      throw new Error('Map creation was not pending');
    }

    fixture.destroy();
    pendingCreation.resolve(handle);
    await Promise.resolve();
    await Promise.resolve();

    expect(handle.remove).toHaveBeenCalled();
    expect(handle.setVertices).not.toHaveBeenCalled();
  });

  it('adds the typed vertex on Enter instead of submitting', async () => {
    const create = vi.fn().mockReturnValue(of(storedArea));
    const element = await setup({ create });
    setName(element, 'Ikeja GRA');
    clickVertices([
      { lat: 6.5, lng: 3.37 },
      { lat: 6.52, lng: 3.4 },
      { lat: 6.48, lng: 3.42 },
    ]);

    const latitude = element.querySelector<HTMLInputElement>('#vertex-latitude');
    const longitude = element.querySelector<HTMLInputElement>('#vertex-longitude');
    if (!latitude || !longitude) {
      throw new Error('Coordinate inputs not rendered');
    }
    latitude.value = '6.55';
    latitude.dispatchEvent(new Event('input'));
    longitude.value = '3.45';
    longitude.dispatchEvent(new Event('input'));
    fixture.detectChanges();

    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true });
    longitude.dispatchEvent(enter);
    fixture.detectChanges();

    expect(enter.defaultPrevented).toBe(true);
    expect(create).not.toHaveBeenCalled();
    expect(element.textContent).toContain('4 vertices placed');
    expect(element.textContent).toContain('Last vertex: 6.550000, 3.450000');
    expect(latitude.value).toBe('');
    expect(longitude.value).toBe('');
  });

  it('shows a coordinate error on Enter with empty fields instead of submitting', async () => {
    const create = vi.fn();
    const element = await setup({ create });
    setName(element, 'Ikeja GRA');
    clickVertices([
      { lat: 6.5, lng: 3.37 },
      { lat: 6.52, lng: 3.4 },
      { lat: 6.48, lng: 3.42 },
    ]);

    const latitude = element.querySelector<HTMLInputElement>('#vertex-latitude');
    if (!latitude) {
      throw new Error('Latitude input not rendered');
    }
    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true });
    latitude.dispatchEvent(enter);
    fixture.detectChanges();

    expect(enter.defaultPrevented).toBe(true);
    expect(create).not.toHaveBeenCalled();
    expect(element.textContent).toContain('Enter both a latitude and a longitude');
    expect(element.textContent).toContain('3 vertices placed');
  });

  it('blocks finishing and submitting a self-intersecting polygon', async () => {
    const create = vi.fn();
    const element = await setup({ create });
    setName(element, 'Bowtie');
    clickVertices([
      { lat: 6.4, lng: 3.3 },
      { lat: 6.6, lng: 3.5 },
      { lat: 6.4, lng: 3.5 },
      { lat: 6.6, lng: 3.3 },
    ]);

    button(element, 'Finish polygon').click();
    fixture.detectChanges();
    expect(element.textContent).toContain('crosses or touches itself');
    expect(element.textContent).toContain('4 vertices placed');
    expect(element.textContent).not.toContain('Polygon finished');

    submit(element);
    expect(create).not.toHaveBeenCalled();
    expect(element.textContent).toContain('crosses or touches itself');

    button(element, 'Clear polygon').click();
    fixture.detectChanges();
    clickVertices([
      { lat: 6.5, lng: 3.37 },
      { lat: 6.52, lng: 3.4 },
      { lat: 6.48, lng: 3.42 },
    ]);
    button(element, 'Finish polygon').click();
    fixture.detectChanges();
    expect(element.textContent).toContain('Polygon finished');
    expect(element.textContent).not.toContain('crosses or touches itself');
  });
});
