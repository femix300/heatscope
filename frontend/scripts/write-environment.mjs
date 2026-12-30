import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const DEFAULT_API_BASE_URL = 'http://localhost:8000/api/v1';
export const DEFAULT_APP_ENV = 'production';

export function frontendConfig(env = process.env) {
  const apiBaseUrl = (env.FRONTEND_API_BASE_URL ?? DEFAULT_API_BASE_URL).trim().replace(/\/+$/, '');
  const appEnv = (env.FRONTEND_APP_ENV ?? DEFAULT_APP_ENV).trim();

  let url;
  try {
    url = new URL(apiBaseUrl);
  } catch {
    throw new Error('FRONTEND_API_BASE_URL must be an absolute http or https URL.');
  }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
    throw new Error(
      'FRONTEND_API_BASE_URL must be an absolute http or https URL without credentials.',
    );
  }
  if (url.search || url.hash) {
    throw new Error('FRONTEND_API_BASE_URL must not contain a query string or fragment.');
  }
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(appEnv)) {
    throw new Error(
      'FRONTEND_APP_ENV must contain only letters, numbers, hyphens, and underscores.',
    );
  }

  return { apiBaseUrl, apiOrigin: url.origin, appEnv };
}

export function environmentFile(config) {
  return `export const environment = {\n  apiBaseUrl: '${config.apiBaseUrl}',\n  appEnv: '${config.appEnv}',\n} as const;\n`;
}

export function nginxConfig(template, config) {
  if (!template.includes('__API_ORIGIN__')) {
    throw new Error('nginx template is missing the __API_ORIGIN__ placeholder.');
  }
  return template.replaceAll('__API_ORIGIN__', config.apiOrigin);
}

function main() {
  const frontendDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
  const config = frontendConfig();
  writeFileSync(
    resolve(frontendDir, 'src/environments/environment.production.ts'),
    environmentFile(config),
  );
  const template = readFileSync(resolve(frontendDir, 'nginx.conf.template'), 'utf8');
  writeFileSync(resolve(frontendDir, 'nginx.generated.conf'), nginxConfig(template, config));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main();
}
