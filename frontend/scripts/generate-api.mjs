import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const backendDir = resolve(frontendDir, '..', 'backend');
const snapshot = resolve(frontendDir, 'src/app/api/openapi.json');
const exporter = resolve(frontendDir, '..', 'tools/export_openapi.py');

function run(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, stdio: 'inherit' });
  if (result.error) {
    throw result.error;
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }
}

const venvPython = resolve(backendDir, '.venv/bin/python');
if (existsSync(venvPython)) {
  run(venvPython, [exporter, snapshot], backendDir);
} else {
  run('uv', ['run', 'python', exporter, snapshot], backendDir);
}
run(resolve(frontendDir, 'node_modules/.bin/openapi-ts'), [], frontendDir);
