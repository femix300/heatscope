import { spawnSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const committedDir = resolve(frontendDir, 'src/app/api/generated');
const tempDir = mkdtempSync(join(tmpdir(), 'heatscope-api-'));
const generatedDir = join(tempDir, 'generated');

function filesUnder(dir, base = dir) {
  return readdirSync(dir)
    .flatMap((entry) => {
      const path = join(dir, entry);
      return statSync(path).isDirectory() ? filesUnder(path, base) : [relative(base, path)];
    })
    .sort();
}

try {
  const result = spawnSync(
    resolve(frontendDir, 'node_modules/.bin/openapi-ts'),
    [
      '--input',
      'src/app/api/openapi.json',
      '--output',
      generatedDir,
      '--plugins',
      '@hey-api/typescript',
    ],
    { cwd: frontendDir, stdio: 'inherit' },
  );
  if (result.error) {
    throw result.error;
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }

  const committed = filesUnder(committedDir);
  const generated = filesUnder(generatedDir);
  const differs =
    committed.length !== generated.length ||
    committed.some((file, index) => file !== generated[index]) ||
    committed.some(
      (file) =>
        readFileSync(join(committedDir, file), 'utf8') !==
        readFileSync(join(generatedDir, file), 'utf8'),
    );
  if (differs) {
    console.error('Generated API types are stale; run npm run generate:api in frontend/.');
    process.exit(1);
  }
} finally {
  rmSync(tempDir, { recursive: true, force: true });
}
