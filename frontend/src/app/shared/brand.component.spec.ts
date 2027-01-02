import { TestBed } from '@angular/core/testing';

import { BrandComponent } from './brand.component';

describe('BrandComponent', () => {
  it('renders the scope mark and heat/scope wordmark', async () => {
    await TestBed.configureTestingModule({ imports: [BrandComponent] }).compileComponents();
    const fixture = TestBed.createComponent(BrandComponent);
    fixture.detectChanges();
    const element = fixture.nativeElement as HTMLElement;
    expect(element.querySelector('svg.mark')).not.toBeNull();
    expect(element.textContent?.trim()).toBe('heatscope');
    expect(element.querySelector('.scope')?.textContent).toBe('scope');
  });
});
