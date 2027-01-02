import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { BrandComponent } from '../../shared/brand.component';

@Component({
  selector: 'app-legal-layout',
  imports: [RouterLink, BrandComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="legal-page">
      <a class="brand" routerLink="/login" aria-label="HeatScope">
        <app-brand />
      </a>
      <h1>{{ title() }}</h1>
      <p class="legal-intro">{{ intro() }}</p>
      <p class="legal-updated">Last updated 2 January 2027</p>
      <div class="legal-body">
        <ng-content />
      </div>
      <nav class="legal-links" aria-label="Legal pages">
        <a routerLink="/terms">Terms</a>
        <a routerLink="/privacy">Privacy</a>
        <a routerLink="/login">Log in</a>
      </nav>
    </section>
  `,
  styleUrl: './legal-page.css',
})
export class LegalLayoutComponent {
  readonly title = input.required<string>();
  readonly intro = input.required<string>();
}
