import { signal } from '@angular/core';
import { TestBed, type ComponentFixture } from '@angular/core/testing';
import { HttpErrorResponse } from '@angular/common/http';
import { of, throwError, type Observable } from 'rxjs';

import { AuthService } from '../../core/auth.service';
import { ApiKeysApiService, type ApiKeySummary, type CreatedApiKey } from './api-keys-api.service';
import { ApiKeysComponent } from './api-keys.component';

const activeKey: ApiKeySummary = {
  id: 'key-1',
  name: 'Nightly export',
  prefix: 'hs_live_ab12',
  expiresAt: '2999-01-01T00:00:00Z',
  lastUsedAt: '2027-01-01T10:00:00Z',
  revokedAt: null,
  createdAt: '2026-12-30T10:00:00Z',
  isActive: true,
};

const revokedKey: ApiKeySummary = {
  ...activeKey,
  id: 'key-2',
  name: 'Old script',
  prefix: 'hs_live_zz99',
  expiresAt: null,
  lastUsedAt: null,
  revokedAt: '2027-01-01T11:00:00Z',
  isActive: false,
};

const expiredKey: ApiKeySummary = {
  ...activeKey,
  id: 'key-3',
  name: 'Forgotten key',
  prefix: 'hs_live_old1',
  expiresAt: '2020-01-01T00:00:00Z',
  isActive: false,
};

const createdKey: CreatedApiKey = {
  id: 'key-4',
  name: 'New script',
  prefix: 'hs_live_new1',
  apiKey: 'hs_live_new1_secret-value',
  expiresAt: '2027-04-02T00:00:00Z',
  createdAt: '2027-01-02T00:00:00Z',
};

interface ApiMock {
  list: ReturnType<typeof vi.fn<() => Observable<ApiKeySummary[]>>>;
  create: ReturnType<typeof vi.fn<() => Observable<CreatedApiKey>>>;
  revoke: ReturnType<typeof vi.fn<() => Observable<string>>>;
}

function apiMock(overrides: Partial<ApiMock> = {}): ApiMock {
  return {
    list: vi.fn(() => of([activeKey, revokedKey, expiredKey])),
    create: vi.fn(() => of(createdKey)),
    revoke: vi.fn(() => of('API key revoked.')),
    ...overrides,
  };
}

describe('ApiKeysComponent', () => {
  let fixture: ComponentFixture<ApiKeysComponent>;
  const user = signal<{ id: string } | null>({ id: 'user-1' });

  async function setup(api: ApiMock): Promise<HTMLElement> {
    TestBed.resetTestingModule();
    user.set({ id: 'user-1' });
    await TestBed.configureTestingModule({
      imports: [ApiKeysComponent],
      providers: [
        { provide: ApiKeysApiService, useValue: api },
        { provide: AuthService, useValue: { user } },
      ],
    }).compileComponents();
    fixture = TestBed.createComponent(ApiKeysComponent);
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  function buttonByText(element: HTMLElement, text: string): HTMLButtonElement {
    const button = [...element.querySelectorAll('button')].find(
      (candidate) => candidate.textContent?.trim() === text,
    );
    if (!button) {
      throw new Error(`No button with text "${text}"`);
    }
    return button;
  }

  function fillCreateForm(element: HTMLElement, name: string, expiry: string): void {
    const nameInput = element.querySelector<HTMLInputElement>('#api-key-name');
    const expirySelect = element.querySelector<HTMLSelectElement>('#api-key-expiry');
    if (!nameInput || !expirySelect) {
      throw new Error('Create form controls not found');
    }
    nameInput.value = name;
    nameInput.dispatchEvent(new Event('input'));
    expirySelect.value = expiry;
    expirySelect.dispatchEvent(new Event('change'));
    fixture.detectChanges();
  }

  it('lists keys with prefix, dates, and status pills, plus honest scope copy', async () => {
    const element = await setup(apiMock());
    const text = element.textContent ?? '';
    expect(text).toContain('read-only access to your analyses');
    expect(text).toContain('Anyone with a key can read your analyses');
    expect(text).toContain('Nightly export');
    expect(text).toContain('hs_live_ab12');
    expect(text).toContain('Active');
    expect(text).toContain('Revoked');
    expect(text).toContain('Expired');
    expect(text).toContain('Never used');
    expect(text).not.toContain('secret-value');
    // Only the active key offers a revoke action.
    expect(element.querySelectorAll('button[aria-label^="Revoke "]')).toHaveLength(1);
  });

  it('shows the empty state when there are no keys', async () => {
    const element = await setup(apiMock({ list: vi.fn(() => of([])) }));
    expect(element.textContent).toContain('No API keys yet');
  });

  it('shows a load error and retries', async () => {
    let calls = 0;
    const list = vi.fn((): Observable<ApiKeySummary[]> => {
      calls += 1;
      return calls === 1
        ? throwError(
            () =>
              new HttpErrorResponse({
                status: 500,
                error: {
                  success: false,
                  error: { code: 'INTERNAL', message: 'Keys are unavailable.' },
                },
              }),
          )
        : of([activeKey]);
    });
    const element = await setup(apiMock({ list }));
    expect(element.textContent).toContain('Could not load your API keys');
    expect(element.textContent).toContain('Keys are unavailable.');

    buttonByText(element, 'Try again').click();
    fixture.detectChanges();
    expect(element.textContent).toContain('Nightly export');
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('creates a key, reveals the secret once, copies it, and dismisses it', async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    const api = apiMock();
    const element = await setup(api);

    fillCreateForm(element, '  New script  ', '90');
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();

    expect(api.create).toHaveBeenCalledWith({ name: 'New script', expiresInDays: 90 });
    const revealInput = element.querySelector<HTMLInputElement>('#revealed-api-key');
    expect(revealInput?.value).toBe('hs_live_new1_secret-value');
    expect(element.textContent).toContain('shown only once and will not be shown again');
    // The new key joins the list by prefix while the secret is revealed.
    expect(element.textContent).toContain('hs_live_new1');
    // Creating another key is blocked until the secret is dismissed.
    expect(buttonByText(element, 'Create API key').disabled).toBe(true);

    buttonByText(element, 'Copy key').click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(writeText).toHaveBeenCalledWith('hs_live_new1_secret-value');
    expect(element.textContent).toContain('Copied to your clipboard.');

    buttonByText(element, 'I have saved this key').click();
    fixture.detectChanges();
    expect(element.querySelector('#revealed-api-key')).toBeNull();
    expect(element.innerHTML).not.toContain('secret-value');
    expect(buttonByText(element, 'Create API key').disabled).toBe(false);
  });

  it('creates a non-expiring key without sending expiresInDays', async () => {
    const api = apiMock();
    const element = await setup(api);
    fillCreateForm(element, 'Forever key', '');
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    expect(api.create).toHaveBeenCalledWith({ name: 'Forever key' });
  });

  it('blocks creation without a name and surfaces server errors', async () => {
    const api = apiMock({
      create: vi.fn(() =>
        throwError(
          () =>
            new HttpErrorResponse({
              status: 422,
              error: {
                success: false,
                error: {
                  code: 'VALIDATION_ERROR',
                  message: 'Check the fields below.',
                  details: [{ field: 'name', issue: 'That name is already used.' }],
                },
              },
            }),
        ),
      ),
    });
    const element = await setup(api);

    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    expect(api.create).not.toHaveBeenCalled();
    expect(element.textContent).toContain('This field is required.');

    fillCreateForm(element, 'Duplicate', '');
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    expect(element.textContent).toContain('That name is already used.');
    expect(element.querySelector('#revealed-api-key')).toBeNull();
  });

  it('revokes only after inline confirmation and updates the pill', async () => {
    const api = apiMock();
    const element = await setup(api);

    element.querySelector<HTMLButtonElement>('button[aria-label="Revoke Nightly export"]')?.click();
    fixture.detectChanges();
    expect(element.textContent).toContain('Anything using it will stop working immediately.');
    expect(api.revoke).not.toHaveBeenCalled();

    buttonByText(element, 'Cancel').click();
    fixture.detectChanges();
    expect(api.revoke).not.toHaveBeenCalled();

    element.querySelector<HTMLButtonElement>('button[aria-label="Revoke Nightly export"]')?.click();
    fixture.detectChanges();
    buttonByText(element, 'Revoke').click();
    fixture.detectChanges();

    expect(api.revoke).toHaveBeenCalledWith('key-1');
    expect(element.textContent).toContain('API key revoked.');
    const pills = [...element.querySelectorAll('.status-pill')].map((pill) =>
      pill.textContent?.trim(),
    );
    expect(pills).toEqual(['Revoked', 'Revoked', 'Expired']);
  });

  it('keeps the key active and reports a failed revoke', async () => {
    const api = apiMock({
      revoke: vi.fn(() =>
        throwError(
          () =>
            new HttpErrorResponse({
              status: 500,
              error: {
                success: false,
                error: { code: 'INTERNAL', message: 'Revoke failed on the server.' },
              },
            }),
        ),
      ),
    });
    const element = await setup(api);
    element.querySelector<HTMLButtonElement>('button[aria-label="Revoke Nightly export"]')?.click();
    fixture.detectChanges();
    buttonByText(element, 'Revoke').click();
    fixture.detectChanges();
    expect(element.textContent).toContain('Revoke failed on the server.');
    expect(element.querySelector('.status-active')?.textContent?.trim()).toBe('Active');
  });

  it('clears a revealed secret when the signed-in user changes', async () => {
    const api = apiMock();
    const element = await setup(api);
    fillCreateForm(element, 'New script', '');
    element.querySelector('form')?.dispatchEvent(new Event('submit'));
    fixture.detectChanges();
    expect(element.querySelector('#revealed-api-key')).not.toBeNull();

    user.set({ id: 'user-2' });
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(element.querySelector('#revealed-api-key')).toBeNull();
    expect(element.innerHTML).not.toContain('secret-value');
    // The new user's keys are loaded afresh.
    expect(api.list).toHaveBeenCalledTimes(2);
  });
});
