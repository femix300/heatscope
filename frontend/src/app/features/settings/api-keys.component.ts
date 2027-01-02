import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { finalize } from 'rxjs';

import { apiErrorMessage, httpStatus } from '../../core/api-error';
import { AuthService } from '../../core/auth.service';
import { formatDateTime } from '../../shared/format';
import {
  applyServerFieldErrors,
  clearServerErrors,
  clearServerErrorsOnEdit,
  controlError,
  hasServerErrors,
  trimmedRequired,
} from '../auth/auth-form';
import { ApiKeysApiService, type ApiKeySummary, type CreatedApiKey } from './api-keys-api.service';

type ApiKeyStatus = 'active' | 'revoked' | 'expired' | 'inactive';

const EXPIRY_OPTIONS: readonly { value: string; label: string }[] = [
  { value: '', label: 'Never expires' },
  { value: '30', label: '30 days' },
  { value: '90', label: '90 days' },
  { value: '180', label: '180 days' },
  { value: '365', label: '365 days' },
];

@Component({
  selector: 'app-api-keys',
  imports: [ReactiveFormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <main class="page">
      <header class="page-header">
        <div>
          <h1>API keys</h1>
          <p>
            API keys give read-only access to your analyses and their CSV/JSON export. Anyone with a
            key can read your analyses, so treat each key like a password: store it somewhere safe,
            never commit it to a repository, and revoke it as soon as you stop using it.
          </p>
        </div>
      </header>

      @if (notice(); as message) {
        <p class="alert alert-success" role="status">{{ message }}</p>
      }
      @if (actionError(); as message) {
        <p class="alert alert-error" role="alert">{{ message }}</p>
      }

      @if (createdKey(); as created) {
        <section class="card panel reveal" aria-labelledby="reveal-heading">
          <h2 id="reveal-heading">Your new API key</h2>
          <p class="alert alert-warning" role="alert">
            Copy this key now. For your security it is shown only once and will not be shown again;
            if you lose it, revoke it and create a new one.
          </p>
          <div class="field">
            <label for="revealed-api-key">API key for "{{ created.name }}"</label>
            <div class="reveal-row">
              <input
                #revealedKeyInput
                id="revealed-api-key"
                type="text"
                readonly
                [value]="created.apiKey"
                (focus)="revealedKeyInput.select()"
              />
              <button type="button" class="button" (click)="copyKey(revealedKeyInput)">
                Copy key
              </button>
            </div>
            @if (copied()) {
              <p class="hint" role="status">Copied to your clipboard.</p>
            }
            @if (copyError(); as message) {
              <p class="field-error" role="alert">{{ message }}</p>
            }
          </div>
          <button type="button" class="button button-secondary" (click)="dismissReveal()">
            I have saved this key
          </button>
        </section>
      }

      <section class="card panel form-card" aria-labelledby="create-heading">
        <h2 id="create-heading">Create a key</h2>
        <form [formGroup]="form" (ngSubmit)="submit()" novalidate>
          <div class="field">
            <label for="api-key-name">Name</label>
            <input
              id="api-key-name"
              type="text"
              formControlName="name"
              autocomplete="off"
              placeholder="For example: nightly export script"
              [attr.aria-invalid]="errorFor('name') ? 'true' : null"
              [attr.aria-describedby]="errorFor('name') ? 'api-key-name-error' : null"
            />
            @if (errorFor('name'); as message) {
              <p class="field-error" id="api-key-name-error" role="alert">{{ message }}</p>
            }
          </div>
          <div class="field">
            <label for="api-key-expiry">Expires after</label>
            <select
              id="api-key-expiry"
              formControlName="expiresInDays"
              [attr.aria-invalid]="errorFor('expiresInDays') ? 'true' : null"
              [attr.aria-describedby]="
                errorFor('expiresInDays') ? 'api-key-expiry-error' : 'api-key-expiry-hint'
              "
            >
              @for (option of expiryOptions; track option.value) {
                <option [value]="option.value">{{ option.label }}</option>
              }
            </select>
            <p class="hint" id="api-key-expiry-hint">
              An expiry limits how long a leaked key stays usable. You can revoke a key at any time
              either way.
            </p>
            @if (errorFor('expiresInDays'); as message) {
              <p class="field-error" id="api-key-expiry-error" role="alert">{{ message }}</p>
            }
          </div>
          @if (formError(); as message) {
            <p class="alert alert-error" role="alert">{{ message }}</p>
          }
          <button type="submit" class="button" [disabled]="creating() || createdKey() !== null">
            {{ creating() ? 'Creating...' : 'Create API key' }}
          </button>
          @if (createdKey() !== null) {
            <p class="hint">
              Save the key above and dismiss it before creating another one, so the shown secret is
              not lost.
            </p>
          }
        </form>
      </section>

      <section aria-labelledby="keys-heading">
        <h2 id="keys-heading">Your keys</h2>
        @if (loading() && keys().length === 0) {
          <section class="card loading-state" aria-live="polite">
            <h3>Loading API keys</h3>
            <p class="muted">Fetching your keys.</p>
            <div class="skeleton-rows" aria-hidden="true">
              <span></span><span></span><span></span>
            </div>
          </section>
        } @else if (loadError(); as message) {
          <section class="card empty-state">
            <h3>Could not load your API keys</h3>
            <p class="alert alert-error" role="alert">{{ message }}</p>
            <button type="button" class="button" (click)="load()">Try again</button>
          </section>
        } @else if (keys().length === 0) {
          <section class="card empty-state">
            <h3>No API keys yet</h3>
            <p class="muted">
              Create a key above to read your analyses and export them from your own scripts.
            </p>
          </section>
        } @else {
          <div class="card table-wrap">
            <table>
              <caption class="sr-only">
                Your API keys. Only each key's prefix is shown; the full secret is never listed.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Key</th>
                  <th scope="col">Status</th>
                  <th scope="col">Created</th>
                  <th scope="col">Expires</th>
                  <th scope="col">Last used</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                @for (key of keys(); track key.id) {
                  <tr>
                    <td>{{ key.name }}</td>
                    <td>
                      <code>{{ key.prefix }}</code>
                    </td>
                    <td>
                      <span [class]="'status-pill status-' + statusOf(key)">
                        {{ statusLabel(key) }}
                      </span>
                    </td>
                    <td>{{ formatDateTime(key.createdAt) }} UTC</td>
                    <td>
                      {{ key.expiresAt ? formatDateTime(key.expiresAt) + ' UTC' : 'Never' }}
                    </td>
                    <td>
                      {{ key.lastUsedAt ? formatDateTime(key.lastUsedAt) + ' UTC' : 'Never used' }}
                    </td>
                    <td>
                      @if (confirmRevokeId() === key.id) {
                        <div
                          class="confirm-revoke"
                          role="group"
                          [attr.aria-label]="'Confirm revoking ' + key.name"
                        >
                          <span>
                            Revoke this key? Anything using it will stop working immediately.
                          </span>
                          <button
                            type="button"
                            class="button button-danger"
                            [disabled]="revokingId() !== null"
                            (click)="revoke(key)"
                          >
                            {{ revokingId() === key.id ? 'Revoking...' : 'Revoke' }}
                          </button>
                          <button
                            type="button"
                            class="button button-secondary"
                            [disabled]="revokingId() !== null"
                            (click)="confirmRevokeId.set(null)"
                          >
                            Cancel
                          </button>
                        </div>
                      } @else if (key.isActive) {
                        <button
                          type="button"
                          class="button button-secondary"
                          [attr.aria-label]="'Revoke ' + key.name"
                          [disabled]="revokingId() !== null"
                          (click)="confirmRevokeId.set(key.id)"
                        >
                          Revoke
                        </button>
                      } @else {
                        <span class="muted">No actions</span>
                      }
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      </section>
    </main>
  `,
  styles: `
    .panel {
      padding: 1.3rem 0;
      margin-bottom: 1rem;
    }
    .panel.form-card {
      padding: 1.3rem;
    }
    .panel h2 {
      margin-top: 0;
    }
    .reveal {
      border: 1px solid #f2c94c;
      border-radius: 14px;
      padding: 1.3rem;
    }
    .reveal-row {
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
    }
    .reveal-row input {
      flex: 1 1 18rem;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }
    code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      overflow-wrap: anywhere;
    }
    .status-pill {
      display: inline-flex;
      border-radius: 999px;
      padding: 0.2rem 0.6rem;
      font-size: 0.78rem;
      font-weight: 700;
      white-space: nowrap;
    }
    .status-active {
      background: #dcfce7;
      color: #166534;
    }
    .status-revoked {
      background: #fee4e2;
      color: var(--danger);
    }
    .status-expired,
    .status-inactive {
      background: #e8edf5;
      color: #334155;
    }
    .confirm-revoke {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.5rem;
      min-width: 14rem;
    }
    .confirm-revoke .button,
    td .button {
      min-height: 2.35rem;
      padding: 0.4rem 0.8rem;
      font-size: 0.9rem;
    }
    /* Page tokens alias the foundation variables, with dark fallbacks so
       these pages stay legible if rendered without the global sheet. */
    :host {
      --hs-bg: var(--bg, #0a0a0a);
      --hs-surface: var(--surface, #141414);
      --hs-text: var(--text, var(--ink, #f0f0f0));
      --hs-muted: var(--muted, #b8b8b8);
      --hs-accent: var(--accent, #e8ff47);
      --hs-border: var(--border, #2a2a2a);
      --hs-display: var(--font-display, 'Bricolage Grotesque', Inter, system-ui, sans-serif);
      --hs-body: var(--font-body, Inter, system-ui, sans-serif);
      --hs-mono: var(--font-mono, 'IBM Plex Mono', ui-monospace, SFMono-Regular, monospace);
      /* Legacy names still referenced by the rules above. */
      --ink: var(--hs-text);
      --teal: var(--hs-accent);
      --teal-dark: var(--hs-accent);
      --amber: #f59e0b;
      --danger: #ff8a80;
      --surface-muted: #1c1c1c;
      --focus: var(--hs-accent);
      display: block;
      background: var(--hs-bg);
      color: var(--hs-text);
      font-family: var(--hs-body);
    }
    .page-header {
      align-items: flex-end;
    }
    .muted,
    .hint {
      color: var(--hs-muted);
    }
    .danger-text {
      color: #ff8a80;
    }
    .button-secondary.danger-text:hover:not(:disabled) {
      border-color: #ef4444;
      color: #ff8a80;
    }
    input[type='checkbox'],
    input[type='radio'] {
      accent-color: var(--hs-accent);
    }
    .alert {
      border-radius: 14px;
      animation: hs-slide-in 200ms ease-out both;
    }
    .empty-state,
    .loading-state {
      padding: clamp(2rem, 6vw, 3rem) 0;
      text-align: left;
    }
    .empty-state h2,
    .empty-state h3,
    .loading-state h2,
    .loading-state h3 {
      font-size: 1.4rem;
    }
    .empty-state p,
    .loading-state p {
      max-width: 38rem;
      line-height: 1.6;
    }
    .skeleton-rows {
      display: grid;
      gap: 0.65rem;
      max-width: 34rem;
      margin-top: 1.75rem;
    }
    .skeleton-rows span {
      height: 0.85rem;
      border-radius: 999px;
      background: #262626;
      animation: hs-pulse 1.4s ease-in-out infinite;
    }
    .skeleton-rows span:nth-child(2) {
      width: 72%;
      animation-delay: 150ms;
    }
    .skeleton-rows span:nth-child(3) {
      width: 48%;
      animation-delay: 300ms;
    }
    th {
      /* Muted, not faint: small mono headers still need AA contrast. */
      color: var(--hs-muted);
    }
    code {
      font-family: var(--hs-mono);
    }
    @keyframes hs-slide-in {
      from {
        opacity: 0;
        transform: translateY(6px);
      }
    }
    @keyframes hs-pulse {
      50% {
        opacity: 0.45;
      }
    }
    @media (max-width: 720px) {
      .page-header {
        align-items: stretch;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .alert,
      .skeleton-rows span {
        animation: none !important;
      }
    }

    .panel {
      max-width: 52rem;
      padding: clamp(1.3rem, 3.5vw, 2rem) 0;
      margin-bottom: 1.25rem;
    }
    .panel.form-card,
    .panel.reveal {
      padding: clamp(1.3rem, 3.5vw, 2rem);
    }
    .reveal {
      border-color: rgb(245 158 11 / 60%);
      background: var(--hs-surface);
      animation: hs-slide-in 220ms ease-out both;
    }
    .reveal-row input {
      border: 1px solid var(--hs-border);
      border-radius: 10px;
      padding: 0.7rem 0.85rem;
      background: var(--hs-bg);
      color: var(--hs-accent);
      font-family: var(--hs-mono);
      font-size: 0.92rem;
    }
    code {
      color: var(--hs-accent);
      font-size: 0.9rem;
    }
    .status-pill {
      font-family: var(--hs-mono);
      font-size: 0.72rem;
      font-weight: 500;
      letter-spacing: 0.04em;
    }
    .status-active {
      background: rgb(232 255 71 / 14%);
      color: var(--hs-accent);
    }
    .status-revoked {
      background: rgb(239 68 68 / 14%);
      color: #ff9d94;
    }
    .status-expired,
    .status-inactive {
      background: rgb(255 255 255 / 8%);
      color: var(--hs-muted);
    }
    #keys-heading {
      margin: 2rem 0 1rem;
      font-size: 1.4rem;
    }
  `,
})
export class ApiKeysComponent implements OnInit {
  private readonly api = inject(ApiKeysApiService);
  private readonly auth = inject(AuthService);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly expiryOptions = EXPIRY_OPTIONS;
  protected readonly form = new FormGroup({
    name: new FormControl('', {
      nonNullable: true,
      validators: [trimmedRequired, Validators.maxLength(120)],
    }),
    expiresInDays: new FormControl('', { nonNullable: true }),
  });

  protected readonly keys = signal<ApiKeySummary[]>([]);
  protected readonly loading = signal(true);
  protected readonly loadError = signal<string | null>(null);
  protected readonly notice = signal<string | null>(null);
  protected readonly actionError = signal<string | null>(null);
  protected readonly formError = signal<string | null>(null);
  protected readonly creating = signal(false);
  protected readonly createdKey = signal<CreatedApiKey | null>(null);
  protected readonly copied = signal(false);
  protected readonly copyError = signal<string | null>(null);
  protected readonly confirmRevokeId = signal<string | null>(null);
  protected readonly revokingId = signal<string | null>(null);

  protected readonly formatDateTime = formatDateTime;

  private loadGeneration = 0;

  constructor() {
    const subscription = clearServerErrorsOnEdit(this.form);
    this.destroyRef.onDestroy(() => subscription.unsubscribe());
    // Identity change (for example a cross-tab login as someone else) must
    // clear everything on this page, above all a revealed secret: it belongs
    // to the previous user and must never be shown to the new one.
    let lastUserId: string | null | undefined;
    effect(() => {
      const userId = this.auth.user()?.id ?? null;
      if (lastUserId === undefined) {
        lastUserId = userId;
        return;
      }
      if (userId === lastUserId) {
        return;
      }
      lastUserId = userId;
      this.resetForIdentityChange();
      if (userId !== null) {
        this.load();
      }
    });
  }

  ngOnInit(): void {
    this.load();
  }

  protected errorFor(controlName: 'name' | 'expiresInDays'): string | null {
    return controlError(this.form.controls[controlName]);
  }

  protected statusOf(key: ApiKeySummary): ApiKeyStatus {
    if (key.revokedAt) {
      return 'revoked';
    }
    if (key.expiresAt && new Date(key.expiresAt).getTime() <= Date.now()) {
      return 'expired';
    }
    return key.isActive ? 'active' : 'inactive';
  }

  protected statusLabel(key: ApiKeySummary): string {
    const status = this.statusOf(key);
    return status.charAt(0).toUpperCase() + status.slice(1);
  }

  protected load(): void {
    const generation = ++this.loadGeneration;
    const userId = this.currentUserId();
    this.loading.set(true);
    this.loadError.set(null);
    this.api
      .list()
      .pipe(
        finalize(() => {
          if (generation === this.loadGeneration) {
            this.loading.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (keys) => {
          if (generation === this.loadGeneration && userId === this.currentUserId()) {
            this.keys.set(keys);
          }
        },
        error: (error: unknown) => {
          if (generation === this.loadGeneration && userId === this.currentUserId()) {
            this.loadError.set(apiErrorMessage(error, 'Could not load your API keys. Try again.'));
          }
        },
      });
  }

  protected submit(): void {
    if (this.creating() || this.createdKey() !== null) {
      return;
    }
    this.formError.set(null);
    this.notice.set(null);
    this.actionError.set(null);
    clearServerErrors(this.form);
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const expiresInDays = value.expiresInDays ? Number(value.expiresInDays) : undefined;
    const userId = this.currentUserId();
    this.creating.set(true);
    this.api
      .create({
        name: value.name.trim(),
        ...(expiresInDays !== undefined ? { expiresInDays } : {}),
      })
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.creating.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (created) => {
          if (userId !== this.currentUserId()) {
            // The secret belongs to the previous user; never reveal it to
            // whoever is signed in now.
            return;
          }
          this.createdKey.set(created);
          this.copied.set(false);
          this.copyError.set(null);
          this.keys.update((keys) => [
            {
              id: created.id,
              name: created.name,
              prefix: created.prefix,
              expiresAt: created.expiresAt,
              lastUsedAt: null,
              revokedAt: null,
              createdAt: created.createdAt,
              isActive: true,
            },
            ...keys.filter((key) => key.id !== created.id),
          ]);
          this.form.reset({ name: '', expiresInDays: '' });
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          const unmapped = applyServerFieldErrors(this.form, error, {
            name: 'name',
            expiresInDays: 'expiresInDays',
          });
          this.formError.set(
            unmapped[0] ??
              (hasServerErrors(this.form)
                ? null
                : apiErrorMessage(error, 'Could not create the API key. Try again.')),
          );
        },
      });
  }

  protected async copyKey(input: HTMLInputElement): Promise<void> {
    const created = this.createdKey();
    if (!created) {
      return;
    }
    this.copied.set(false);
    this.copyError.set(null);
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard access is unavailable.');
      }
      await navigator.clipboard.writeText(created.apiKey);
      if (this.createdKey()?.id === created.id) {
        this.copied.set(true);
      }
    } catch {
      // Leave the secret selected so it can be copied by hand.
      input.focus();
      input.select();
      if (this.createdKey()?.id === created.id) {
        this.copyError.set(
          'Copying failed, so the key is selected instead: copy it manually before dismissing this panel.',
        );
      }
    }
  }

  protected dismissReveal(): void {
    this.createdKey.set(null);
    this.copied.set(false);
    this.copyError.set(null);
  }

  protected revoke(key: ApiKeySummary): void {
    if (this.revokingId() !== null) {
      return;
    }
    const userId = this.currentUserId();
    this.revokingId.set(key.id);
    this.notice.set(null);
    this.actionError.set(null);
    this.api
      .revoke(key.id)
      .pipe(
        finalize(() => {
          if (userId === this.currentUserId()) {
            this.revokingId.set(null);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (message) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.confirmRevokeId.set(null);
          this.keys.update((keys) =>
            keys.map((existing) =>
              existing.id === key.id
                ? { ...existing, isActive: false, revokedAt: new Date().toISOString() }
                : existing,
            ),
          );
          // A just-created key that gets revoked must not stay revealed.
          if (this.createdKey()?.id === key.id) {
            this.dismissReveal();
          }
          this.notice.set(message);
        },
        error: (error: unknown) => {
          if (userId !== this.currentUserId()) {
            return;
          }
          this.confirmRevokeId.set(null);
          if (httpStatus(error) === 404) {
            this.notice.set(`"${key.name}" no longer exists, so the list has been refreshed.`);
            this.load();
          } else {
            this.actionError.set(
              apiErrorMessage(error, `Could not revoke "${key.name}". Try again.`),
            );
          }
        },
      });
  }

  private currentUserId(): string | null {
    return this.auth.user()?.id ?? null;
  }

  private resetForIdentityChange(): void {
    this.loadGeneration += 1;
    this.keys.set([]);
    this.loading.set(false);
    this.loadError.set(null);
    this.notice.set(null);
    this.actionError.set(null);
    this.formError.set(null);
    this.creating.set(false);
    this.dismissReveal();
    this.confirmRevokeId.set(null);
    this.revokingId.set(null);
    clearServerErrors(this.form);
    this.form.reset({ name: '', expiresInDays: '' });
  }
}
