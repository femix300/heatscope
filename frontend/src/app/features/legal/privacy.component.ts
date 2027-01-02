import { ChangeDetectionStrategy, Component } from '@angular/core';

import { LegalLayoutComponent } from './legal-layout.component';

@Component({
  selector: 'app-privacy',
  imports: [LegalLayoutComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <app-legal-layout
      title="Privacy policy"
      intro="HeatScope is a portfolio demo, not a commercial service. This page says plainly what it stores, why, and how to get it deleted."
    >
      <h2>What is stored</h2>
      <ul>
        <li>Your email address and, if you give one, your display name.</li>
        <li>
          Your password as an Argon2 hash. The password itself is never stored and cannot be read
          back.
        </li>
        <li>
          API keys as hashes only. A key is shown once when you create it; after that, only its hash
          is kept.
        </li>
        <li>
          Sign-in session records: a hash of each refresh token (never the token itself), plus its
          expiry time and, when they happen, the times it was used and revoked. These records keep
          you signed in and let reused or revoked sessions be rejected.
        </li>
        <li>The areas you draw, the analyses you run, and your monitoring rules and alerts.</li>
      </ul>
      <p>
        That is the whole list. Your data is used only to run your account and show you your own
        areas and results. It is not sold, and it is not shared for marketing.
      </p>

      <h2>Cookies</h2>
      <p>
        HeatScope sets one HttpOnly refresh cookie so you stay signed in between visits. HttpOnly
        means page scripts cannot read it. There are no tracking, advertising, or analytics cookies,
        and no third-party trackers or ads anywhere in the app.
      </p>

      <h2>Weather data requests</h2>
      <p>
        To run an analysis, HeatScope sends the coordinates and dates it needs to
        <a href="https://open-meteo.com/" rel="noopener">Open-Meteo</a>, whose archive data is used
        under CC BY 4.0. Your email address and account details are not sent with those requests.
        The app itself is hosted on free tiers, so the hosting providers process your data only as
        needed to run the service.
      </p>

      <h2>How long data is kept</h2>
      <p>
        Your account data is kept while your account exists. Because HeatScope runs on free tiers,
        the service may sleep, be unavailable, or have its data reset without notice, so stored data
        may also disappear that way.
      </p>
      <p>
        To have your account and its data deleted, email
        <a href="mailto:oluwaseyipeter450@gmail.com">oluwaseyipeter450@gmail.com</a>
        from the address you registered with and ask for deletion. The same address works for any
        other question about your data.
      </p>
    </app-legal-layout>
  `,
  styleUrl: './legal-page.css',
})
export class PrivacyComponent {}
