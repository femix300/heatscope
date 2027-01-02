import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { routes } from '../../app.routes';
import { PrivacyComponent } from './privacy.component';
import { TermsComponent } from './terms.component';

function render(component: typeof TermsComponent | typeof PrivacyComponent): HTMLElement {
  TestBed.configureTestingModule({
    imports: [component],
    providers: [provideRouter([])],
  });
  const fixture = TestBed.createComponent(component);
  fixture.detectChanges();
  return fixture.nativeElement as HTMLElement;
}

describe('legal routes', () => {
  it('exposes terms and privacy publicly, without an auth guard', async () => {
    const terms = routes.find((route) => route.path === 'terms');
    const privacy = routes.find((route) => route.path === 'privacy');

    expect(terms?.canActivate).toBeUndefined();
    expect(privacy?.canActivate).toBeUndefined();
    expect(terms?.title).toBe('Terms of use | HeatScope');
    expect(privacy?.title).toBe('Privacy policy | HeatScope');
    await expect(terms?.loadComponent?.()).resolves.toBe(TermsComponent);
    await expect(privacy?.loadComponent?.()).resolves.toBe(PrivacyComponent);
  });
});

describe('TermsComponent', () => {
  it('states the demo nature, attribution, and contact', () => {
    const element = render(TermsComponent);
    const text = element.textContent ?? '';

    expect(element.querySelector('h1')?.textContent?.trim()).toBe('Terms of use');
    expect(text).toContain('portfolio project');
    expect(text).toContain('not a commercial service');
    expect(text).toContain('free hosting tiers');
    expect(text).toContain('data reset');
    expect(text).toContain('Open-Meteo');
    expect(text).toContain('CC BY 4.0');
    expect(text).toContain('synthetic parts are labelled');
    expect(text).toContain('oluwaseyipeter450@gmail.com');
    const hrefs = [...element.querySelectorAll('.legal-links a')].map((link) =>
      link.getAttribute('href'),
    );
    expect(hrefs).toEqual(['/terms', '/privacy', '/login']);
  });
});

describe('PrivacyComponent', () => {
  it('states what is stored and how to delete it', () => {
    const element = render(PrivacyComponent);
    const text = element.textContent ?? '';

    expect(element.querySelector('h1')?.textContent?.trim()).toBe('Privacy policy');
    expect(text).toContain('email address');
    expect(text).toContain('display name');
    expect(text).toContain('Argon2 hash');
    expect(text).toContain('API keys as hashes only');
    expect(text).toContain('Sign-in session records');
    expect(text).toContain('hash of each refresh token');
    expect(text).toContain('expiry time');
    expect(text).toContain('used and revoked');
    expect(text).toContain('monitoring rules');
    expect(text).toContain('HttpOnly refresh cookie');
    expect(text).toContain('no tracking, advertising, or analytics');
    expect(text).toContain('CC BY 4.0');
    expect(text).toContain('deleted');
    expect(text).toContain('oluwaseyipeter450@gmail.com');
  });
});
