import { defineConfig } from 'vitest/config';

// Standalone config for unit tests — deliberately does not load the SvelteKit
// plugin. We test plain JS modules (e.g. src/lib/markdown.js) that need a DOM
// (DOMPurify), so the jsdom environment is enough.
export default defineConfig({
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.js'],
  },
});
