import { defineConfig } from '@hey-api/openapi-ts';

export default defineConfig({
  input: 'src/app/api/openapi.json',
  output: {
    path: 'src/app/api/generated',
    clean: true,
  },
  plugins: ['@hey-api/typescript'],
});
