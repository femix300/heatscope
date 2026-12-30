import { HttpErrorResponse } from '@angular/common/http';
import { TestBed, type ComponentFixture } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { of, throwError, type Observable } from 'rxjs';

import type { AreaResponse } from '../../api/generated/types.gen';
import { AreasApiService } from '../../core/api/areas-api.service';
import type { Page } from '../../core/api/page';
import { AreaListComponent } from './area-list.component';
import { AreaMapService } from './area-map.service';

const ikeja: AreaResponse = {
  id: 'area-1',
  name: 'Ikeja GRA',
  areaKm2: 12.345,
  createdAt: '2026-12-20T10:00:00Z',
  updatedAt: '2026-12-21T10:00:00Z',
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
};

function page(items: AreaResponse[]): Page<AreaResponse> {
  return {
    items,
    pagination: { page: 1, limit: 10, total: items.length, totalPages: items.length ? 1 : 0 },
  };
}

describe('AreaListComponent', () => {
  let fixture: ComponentFixture<AreaListComponent>;
  const mapHandle = { setAreas: vi.fn(), remove: vi.fn() };

  async function setup(api: Partial<AreasApiService>): Promise<HTMLElement> {
    await TestBed.configureTestingModule({
      imports: [AreaListComponent],
      providers: [
        provideRouter([]),
        { provide: AreasApiService, useValue: api },
        {
          provide: AreaMapService,
          useValue: { createPreview: vi.fn().mockResolvedValue(mapHandle) },
        },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(AreaListComponent);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  it('renders areas with size, vertex count and action links', async () => {
    const list = vi.fn().mockReturnValue(of(page([ikeja])));
    const element = await setup({ list });

    expect(list).toHaveBeenCalledWith({ page: 1, limit: 10, sort: '-createdAt' });
    expect(element.textContent).toContain('Ikeja GRA');
    expect(element.textContent).toContain('12.35');
    expect(mapHandle.setAreas).toHaveBeenCalledWith([ikeja]);
    const analysisLink = element.querySelector<HTMLAnchorElement>(
      'a[aria-label="New analysis for Ikeja GRA"]',
    );
    expect(analysisLink?.getAttribute('href')).toBe('/analyses/new?areaId=area-1');
    const editLink = element.querySelector<HTMLAnchorElement>('a[aria-label="Edit Ikeja GRA"]');
    expect(editLink?.getAttribute('href')).toBe('/areas/area-1/edit');
  });

  it('shows the empty state when there are no areas', async () => {
    const element = await setup({ list: vi.fn().mockReturnValue(of(page([]))) });

    expect(element.textContent).toContain('No areas yet');
    expect(element.textContent).toContain('No areas to show on the map yet');
  });

  it('shows a load error with retry and recovers', async () => {
    let calls = 0;
    const list = vi.fn((): Observable<Page<AreaResponse>> => {
      calls += 1;
      return calls === 1
        ? throwError(
            () =>
              new HttpErrorResponse({
                status: 500,
                error: {
                  success: false,
                  error: { code: 'INTERNAL_ERROR', message: 'Areas are unavailable.' },
                  meta: { requestId: 'req-1', timestamp: '2026-12-29T00:00:00Z' },
                },
              }),
          )
        : of(page([ikeja]));
    });
    const element = await setup({ list });
    expect(element.textContent).toContain('Areas are unavailable.');

    const retry = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'Retry',
    );
    retry?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(element.textContent).toContain('Ikeja GRA');
  });

  it('offers a way back when deletions elsewhere emptied the current page', async () => {
    const list = vi
      .fn()
      .mockReturnValueOnce(
        of({
          items: [],
          pagination: { page: 3, limit: 10, total: 20, totalPages: 2 },
        } satisfies Page<AreaResponse>),
      )
      .mockReturnValue(
        of({
          items: [ikeja],
          pagination: { page: 2, limit: 10, total: 20, totalPages: 2 },
        } satisfies Page<AreaResponse>),
      );
    const element = await setup({ list });

    expect(element.textContent).not.toContain('No areas yet');
    expect(element.textContent).toContain('No areas on this page');
    expect(element.textContent).toContain('20 areas');
    expect(element.textContent).toContain('No areas on this page to show on the map');
    const buttons = [...element.querySelectorAll('button')];
    const previous = buttons.find((button) => button.textContent?.trim() === 'Previous');
    const next = buttons.find((button) => button.textContent?.trim() === 'Next');
    expect(previous?.disabled).toBe(false);
    expect(next?.disabled).toBe(true);

    previous?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(list).toHaveBeenLastCalledWith({ page: 2, limit: 10, sort: '-createdAt' });
    expect(element.textContent).toContain('Ikeja GRA');
  });

  it('recovers to the first page when totalPages collapsed below the current page', async () => {
    const list = vi
      .fn()
      .mockReturnValueOnce(
        of({
          items: [],
          pagination: { page: 2, limit: 10, total: 5, totalPages: 1 },
        } satisfies Page<AreaResponse>),
      )
      .mockReturnValue(
        of({
          items: [ikeja],
          pagination: { page: 1, limit: 10, total: 5, totalPages: 1 },
        } satisfies Page<AreaResponse>),
      );
    const element = await setup({ list });

    expect(element.textContent).toContain('No areas on this page');
    expect(element.textContent).toContain('5 areas');
    const first = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'First',
    );
    expect(first?.disabled).toBe(false);

    first?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(list).toHaveBeenLastCalledWith({ page: 1, limit: 10, sort: '-createdAt' });
    expect(element.textContent).toContain('Ikeja GRA');
  });

  it('treats a 404 on delete as already deleted and refreshes', async () => {
    const list = vi
      .fn()
      .mockReturnValueOnce(of(page([ikeja])))
      .mockReturnValue(of(page([])));
    const deleteArea = vi
      .fn()
      .mockReturnValue(
        throwError(() => new HttpErrorResponse({ status: 404, statusText: 'Not Found' })),
      );
    const element = await setup({ list, delete: deleteArea });

    element.querySelector<HTMLButtonElement>('button[aria-label="Delete Ikeja GRA"]')?.click();
    fixture.detectChanges();
    element
      .querySelector<HTMLButtonElement>('button[aria-label="Confirm delete of Ikeja GRA"]')
      ?.click();
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();

    expect(deleteArea).toHaveBeenCalledWith('area-1');
    expect(list).toHaveBeenCalledTimes(2);
    expect(element.textContent).toContain('was already deleted');
    expect(element.textContent).toContain('No areas yet');
  });
});
