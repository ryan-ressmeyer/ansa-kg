// @vitest-environment node
import { it, expect } from 'vitest';
import config from '../../vite.config.js';

it('proxies API traffic but leaves SPA paths to SvelteKit', () => {
  expect(config.server.proxy['/api']).toBe('http://127.0.0.1:7327');
  expect(config.server.proxy['/nodes']).toBeUndefined();
});
