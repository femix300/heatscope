import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { ApiKeysApiService, type ApiKeySummary, type CreatedApiKey } from './api-keys-api.service';

const summary: ApiKeySummary = {
  id: 'key-1',
  name: 'Nightly export',
  prefix: 'hs_live_ab12',
  expiresAt: '2027-04-01T00:00:00Z',
  lastUsedAt: null,
  revokedAt: null,
  createdAt: '2027-01-02T00:00:00Z',
  isActive: true,
};

function setup() {
  TestBed.resetTestingModule();
  TestBed.configureTestingModule({
    providers: [provideHttpClient(), provideHttpClientTesting(), ApiKeysApiService],
  });
  return {
    service: TestBed.inject(ApiKeysApiService),
    httpMock: TestBed.inject(HttpTestingController),
  };
}

describe('ApiKeysApiService', () => {
  it('lists keys and unwraps the envelope', () => {
    const { service, httpMock } = setup();
    let received: ApiKeySummary[] | undefined;
    service.list().subscribe((keys) => (received = keys));

    const request = httpMock.expectOne((req) => req.url.endsWith('/api-keys'));
    expect(request.request.method).toBe('GET');
    request.flush({
      success: true,
      data: [summary],
      meta: { requestId: 'req-1', timestamp: '2027-01-02T00:00:00Z' },
    });

    expect(received).toEqual([summary]);
    httpMock.verify();
  });

  it('creates a key with an expiry and returns the one-time secret', () => {
    const { service, httpMock } = setup();
    const created: CreatedApiKey = {
      id: 'key-2',
      name: 'Script',
      prefix: 'hs_live_cd34',
      apiKey: 'hs_live_cd34_secret-value',
      expiresAt: '2027-04-02T00:00:00Z',
      createdAt: '2027-01-02T00:00:00Z',
    };
    let received: CreatedApiKey | undefined;
    service.create({ name: 'Script', expiresInDays: 90 }).subscribe((key) => (received = key));

    const request = httpMock.expectOne((req) => req.url.endsWith('/api-keys'));
    expect(request.request.method).toBe('POST');
    expect(request.request.body).toEqual({ name: 'Script', expiresInDays: 90 });
    request.flush({
      success: true,
      data: created,
      meta: { requestId: 'req-2', timestamp: '2027-01-02T00:00:00Z' },
    });

    expect(received).toEqual(created);
    httpMock.verify();
  });

  it('omits expiresInDays from the body when no expiry is chosen', () => {
    const { service, httpMock } = setup();
    service.create({ name: 'Script' }).subscribe();

    const request = httpMock.expectOne((req) => req.url.endsWith('/api-keys'));
    expect(request.request.body).toEqual({ name: 'Script' });
    request.flush({ success: true, data: {}, meta: {} });
    httpMock.verify();
  });

  it('revokes a key by encoded id and returns the server message', () => {
    const { service, httpMock } = setup();
    let received: string | undefined;
    service.revoke('key/with spaces').subscribe((message) => (received = message));

    const request = httpMock.expectOne((req) => req.url.endsWith('/api-keys/key%2Fwith%20spaces'));
    expect(request.request.method).toBe('DELETE');
    request.flush({
      success: true,
      data: { message: 'API key revoked.' },
      meta: { requestId: 'req-3', timestamp: '2027-01-02T00:00:00Z' },
    });

    expect(received).toBe('API key revoked.');
    httpMock.verify();
  });
});
