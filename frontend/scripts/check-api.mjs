import { mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { createClient } from '@hey-api/openapi-ts';

import config from '../openapi-ts.config.mjs';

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
  process.chdir(frontendDir);
  await createClient({
    ...config,
    output: { ...config.output, path: generatedDir },
  });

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
