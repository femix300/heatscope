import { TestBed, type ComponentFixture } from '@angular/core/testing';

import type { PaginationMetaModel } from '../api/generated/types.gen';
import { PaginationControlsComponent } from './pagination-controls.component';

describe('PaginationControlsComponent', () => {
  let fixture: ComponentFixture<PaginationControlsComponent>;
  let emitted: number[];

  async function setup(pagination: PaginationMetaModel): Promise<HTMLElement> {
    emitted = [];
    await TestBed.configureTestingModule({
      imports: [PaginationControlsComponent],
    }).compileComponents();
    fixture = TestBed.createComponent(PaginationControlsComponent);
    fixture.componentRef.setInput('pagination', pagination);
    fixture.componentInstance.pageChange.subscribe((page) => emitted.push(page));
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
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

  it('renders nothing for a single first page', async () => {
    const element = await setup({ page: 1, limit: 10, total: 4, totalPages: 1 });

    expect(element.querySelector('nav')).toBeNull();
  });

  it('emits first, previous and next pages', async () => {
    const element = await setup({ page: 2, limit: 10, total: 25, totalPages: 3 });

    expect(element.textContent).toContain('Page 2 of 3');
    button(element, 'First').click();
    button(element, 'Previous').click();
    button(element, 'Next').click();
    expect(emitted).toEqual([1, 1, 3]);
  });

  it('disables first and previous on the first page', async () => {
    const element = await setup({ page: 1, limit: 10, total: 25, totalPages: 3 });

    expect(button(element, 'First').disabled).toBe(true);
    expect(button(element, 'Previous').disabled).toBe(true);
    expect(button(element, 'Next').disabled).toBe(false);
  });

  it('still renders recovery controls when the page is beyond the last page', async () => {
    // Deletions elsewhere emptied page 3: 20 items left, so totalPages fell
    // to 2 while the requested page stayed 3.
    const element = await setup({ page: 3, limit: 10, total: 20, totalPages: 2 });

    expect(element.textContent).toContain('Page 3 of 2');
    expect(button(element, 'Next').disabled).toBe(true);
    expect(button(element, 'Previous').disabled).toBe(false);
    expect(button(element, 'First').disabled).toBe(false);
    button(element, 'Previous').click();
    button(element, 'First').click();
    expect(emitted).toEqual([2, 1]);
  });

  it('renders recovery controls when totalPages collapsed to one', async () => {
    const element = await setup({ page: 2, limit: 10, total: 5, totalPages: 1 });

    expect(button(element, 'Next').disabled).toBe(true);
    button(element, 'Previous').click();
    expect(emitted).toEqual([1]);
  });

  it('renders recovery controls when everything was deleted', async () => {
    const element = await setup({ page: 2, limit: 10, total: 0, totalPages: 0 });

    expect(button(element, 'Previous').disabled).toBe(false);
    button(element, 'First').click();
    expect(emitted).toEqual([1]);
  });
});
