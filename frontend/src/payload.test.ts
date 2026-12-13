import assert from 'node:assert/strict';
import test from 'node:test';
import { selectKey, validate } from './payload.ts';

const url = 'https://vk.com/wall-123_456';
test('validates a direct post link and converts money exactly', () => {
  assert.deepEqual(validate(' ' + url + ' ', '100,01'), { ok: true, payload: { object_url: url, budget_minor: 10_001 } });
  assert.equal(validate(url, '100000').ok, true);
});
test('rejects foreign, non-community and non-canonical URLs', () => {
  for (const invalid of ['https://vk.com.evil.example/wall-123_456', 'https://vk.com/wall123_456', url + '?a=1', url + '/', 'http://vk.com/wall-123_456']) {
    assert.equal(validate(invalid, '100').ok, false);
  }
});
test('rejects budgets outside the bounds and invalid precision', () => {
  for (const invalid of ['99,99', '100000,01', '100.000', '1e3', '-500']) {
    assert.equal(validate(url, invalid).ok, false);
  }
});
test('retries reuse a key; changed normalized data gets another', () => {
  const first = selectKey(null, { object_url: url, budget_minor: 10000 }, () => 'first');
  assert.equal(selectKey(first, { object_url: url, budget_minor: 10000 }, () => 'unexpected').key, 'first');
  assert.equal(selectKey(first, { object_url: url, budget_minor: 10001 }, () => 'second').key, 'second');
});
