import assert from 'node:assert/strict';
import test from 'node:test';

import { environmentFile, frontendConfig, nginxConfig } from './write-environment.mjs';

test('frontend config defaults to the local Compose API', () => {
  assert.deepEqual(frontendConfig({}), {
    apiBaseUrl: 'http://localhost:8000/api/v1',
    apiOrigin: 'http://localhost:8000',
    appEnv: 'production',
  });
});

test('frontend config derives the CSP origin from the configured API URL', () => {
  const config = frontendConfig({
    FRONTEND_API_BASE_URL: 'https://api.example.test:8443/api/v1/',
    FRONTEND_APP_ENV: 'staging',
  });
  assert.equal(config.apiBaseUrl, 'https://api.example.test:8443/api/v1');
  assert.equal(config.apiOrigin, 'https://api.example.test:8443');
  assert.match(environmentFile(config), /api\.example\.test:8443\/api\/v1/);
  assert.equal(
    nginxConfig('connect-src __API_ORIGIN__;', config),
    'connect-src https://api.example.test:8443;',
  );
});

test('frontend config rejects unsafe or malformed build values', () => {
  assert.throws(() => frontendConfig({ FRONTEND_API_BASE_URL: '/api/v1' }), /absolute/);
  assert.throws(
    () => frontendConfig({ FRONTEND_API_BASE_URL: 'https://user:pass@example.test/api/v1' }),
    /without credentials/,
  );
  assert.throws(() => frontendConfig({ FRONTEND_APP_ENV: "prod'; evil" }), /FRONTEND_APP_ENV/);
});
