import test from 'node:test';
import assert from 'node:assert/strict';
import { parseUrls, safeLink } from './jobs.js';
test('skips duplicates and preserves meaningful query parameters', () => {
  const parsed = parseUrls('https://jobs.example.com/role?id=1#top\nhttps://jobs.example.com/role?id=1\nhttps://jobs.example.com/role?id=2', [{ url: 'https://jobs.example.com/role?id=1' }]);
  assert.deepEqual(parsed.urls, ['https://jobs.example.com/role?id=2']);
  assert.equal(parsed.duplicates, 2);
});
test('reports bad lines without silently saving a partial batch', () => {
  const parsed = parseUrls('https://example.com/job\nnot-a-url\njavascript:alert(1)');
  assert.equal(parsed.errors.length, 2);
  assert.match(parsed.errors[0], /Line 2/);
});
test('rejects credentials and unsafe link schemes', () => {
  assert.equal(safeLink('https://user:password@example.com/job'), null);
  assert.equal(safeLink('javascript:alert(1)'), null);
  assert.equal(safeLink('https://example.com/job'), 'https://example.com/job');
});
