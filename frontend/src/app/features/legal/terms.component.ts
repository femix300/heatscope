import { ChangeDetectionStrategy, Component } from '@angular/core';

import { LegalLayoutComponent } from './legal-layout.component';

@Component({
  selector: 'app-terms',
  imports: [LegalLayoutComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <app-legal-layout
      title="Terms of use"
      intro="HeatScope is a portfolio project built by Peter Ajimoti to show urban heat analysis work. It is a demo, not a commercial service, and using it means accepting the short terms below."
    >
      <h2>What HeatScope is</h2>
      <p>
        HeatScope lets you draw study areas, run temperature analyses, and set up monitoring rules.
        It is provided free, as-is, with no service-level promise, no support commitment, and no
        guarantee that it will stay online.
      </p>
      <p>
        It runs on free hosting tiers. The backend may sleep when idle and take a while to wake, be
        unavailable without notice, or have its data reset. Do not rely on HeatScope to keep
        anything you cannot afford to lose.
      </p>

      <h2>Your account</h2>
      <p>
        You are responsible for your account, your password, and any API keys you create. API keys
        give read-only access to your analyses, so treat each key like a password and revoke it if
        it leaks. Tell us at the contact address below if you think someone else is using your
        account.
      </p>

      <h2>Data and results</h2>
      <p>
        Weather data comes from
        <a href="https://open-meteo.com/" rel="noopener">Open-Meteo</a>, used under the Creative
        Commons Attribution 4.0 International licence (CC BY 4.0). Where an analysis mixes archive
        data with generated values, the synthetic parts are labelled as synthetic wherever they
        appear, including in exports.
      </p>
      <p>
        Results are estimates for exploration and demonstration. They are not a basis for safety,
        health, engineering, or planning decisions, and HeatScope is not responsible for decisions
        made from them.
      </p>

      <h2>Acceptable use</h2>
      <ul>
        <li>Do not try to access another person's account, areas, or analyses.</li>
        <li>Do not overload the service or work around its rate limits.</li>
        <li>Do not use HeatScope for anything unlawful.</li>
      </ul>
      <p>Accounts that break these rules may be removed without notice.</p>

      <h2>Changes</h2>
      <p>
        HeatScope may change, pause, or shut down at any time, and these terms may be updated as it
        does. The date at the top of this page shows the latest version.
      </p>

      <h2>Contact</h2>
      <p>
        Questions about these terms:
        <a href="mailto:oluwaseyipeter450@gmail.com">oluwaseyipeter450@gmail.com</a>.
      </p>
    </app-legal-layout>
  `,
  styleUrl: './legal-page.css',
})
export class TermsComponent {}
