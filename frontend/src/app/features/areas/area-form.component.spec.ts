import { TestBed, type ComponentFixture } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { of } from 'rxjs';

import type { AreaResponse } from '../../api/generated/types.gen';
import { AreasApiService } from '../../core/api/areas-api.service';
import { AreaFormComponent } from './area-form.component';
import { AreaMapService, type DrawingMapHandlers } from './area-map.service';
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

describe('AreaFormComponent', () => {
  let fixture: ComponentFixture<AreaFormComponent>;
  let handlers: DrawingMapHandlers | null;
  const mapHandle = { setVertices: vi.fn(), fitToVertices: vi.fn(), remove: vi.fn() };

  async function setup(api: Partial<AreasApiService>, areaId?: string): Promise<HTMLElement> {
    handlers = null;
    await TestBed.configureTestingModule({
      imports: [AreaFormComponent],
      providers: [
        provideRouter([]),
        { provide: AreasApiService, useValue: api },
        {
          provide: AreaMapService,
          useValue: {
            createDrawing: vi.fn((_element: HTMLElement, drawingHandlers: DrawingMapHandlers) => {
              handlers = drawingHandlers;
              return Promise.resolve(mapHandle);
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
});
