import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// The router serves index.html at / and at /hub/, and all other files from hub/static/app/ below it.
export default defineConfig({
  plugins: [react()],
  base: './',
  build: { outDir: '../thoth_router/static/app', emptyOutDir: true, chunkSizeWarningLimit: 1500 },
  experimental: { renderBuiltUrl: (name, { hostType }) => (hostType === 'html' ? `hub/static/app/${name}` : { relative: true }) },
  test: { environment: 'jsdom' },
});
