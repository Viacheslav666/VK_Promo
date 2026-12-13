import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkDraft } from './payload.ts';
import { postRequest, selectRequestKey } from './transport.ts';

const key = 'key-standard-0001';
const valid = {workspaceId: '4fa25c73-a2c7-4a05-ac24-af4cbf99a077', objectUrl: 'https://vk.com/wall-123_456',
  rubles: '1234,01', start: '2028-02-29', end: '2028-03-01', authorityConfirmed: true, comment: ''};

test('checks a draft and parses the RUB amount as exact minor units', () => {
  const result = checkDraft(valid);
  assert.ok(result.ok);
  assert.equal(result.draft.budgetMinor, 123401);
});

test('rejects external URLs, imprecise budgets and invalid dates', () => {
  const result = checkDraft({...valid, objectUrl: 'https://vk.com.example.org/wall-123_456', rubles: '123,456',
    start: '2028-02-30', end: '2028-02-28', authorityConfirmed: false});
  assert.ok(!result.ok);
  for (const field of ['objectUrl', 'rubles', 'start', 'end', 'authorityConfirmed']) assert.ok(field in result.fields);
});

test('transport does not send anything unless every guard passes', async () => {
  const neverFetch = async () => { assert.fail('transport was invoked'); };
  for (const state of [
    { contractFrozen: false, verifiedSession: true, csrfToken: 'token' },
    { contractFrozen: true, verifiedSession: false, csrfToken: 'token' },
    { contractFrozen: true, verifiedSession: true, csrfToken: null },
    { contractFrozen: true, verifiedSession: true, csrfToken: 'bad\nvalue' },
  ]) await assert.rejects(postRequest({}, key, state, neverFetch));
});

test('transport routes the approved request to the same origin with cookie and CSRF controls', async () => {
  const body = { workspace_id: valid.workspaceId };
  const fakeFetch: typeof fetch = async (url, init) => {
    assert.equal(url, '/v1/requests');
    assert.equal(init?.credentials, 'same-origin');
    assert.equal(init?.mode, 'same-origin');
    assert.equal(init?.redirect, 'error');
    const headers = new Headers(init?.headers);
    assert.equal(headers.get('X-CSRF-Token'), 'token');
    assert.equal(headers.get('Idempotency-Key'), key);
    assert.equal(headers.get('X-Role'), null);
    assert.deepEqual(JSON.parse(String(init?.body)), body);
    return new Response(null, {status: 201});
  };
  const result = await postRequest(body, key, {contractFrozen: true, verifiedSession: true, csrfToken: 'token'}, fakeFetch);
  assert.equal(result.status, 201);
});

test('normalized retries retain their key and changed payloads get a new key', () => {
  const first = selectRequestKey(null, 'first payload', () => 'key-a');
  assert.equal(selectRequestKey(first, 'first payload', () => 'wrong').key, 'key-a');
  assert.equal(selectRequestKey(first, 'other payload', () => 'key-b').key, 'key-b');
});

test('accepts inclusive cent bounds and rejects outside values', () => {
  for (const rubles of ['100', '100000']) assert.ok(checkDraft({...valid, rubles}).ok);
  for (const rubles of ['99,99', '100000,01']) assert.ok(!checkDraft({...valid, rubles}).ok);
});

test('direct community and post IDs have one to nineteen digits without leading zeroes', () => {
  const withUrl = (tail: string) => checkDraft({...valid, objectUrl: 'https://vk.com/wall-' + tail});
  assert.ok(withUrl('1_1').ok);
  assert.ok(withUrl('1234567890123456789_1234567890123456789').ok);
  for (const tail of ['0_1', '1_01', '12345678901234567890_1', '1_12345678901234567890']) assert.ok(!withUrl(tail).ok);
});

test('request keys accept only 16–128 allowed ASCII characters', async () => {
  const guard = {contractFrozen: true, verifiedSession: true, csrfToken: 'token'};
  const pass = async () => new Response(null, {status: 201});
  const neverFetch = async () => { assert.fail('transport was invoked'); };
  for (const validKey of ['A'.repeat(16), 'AZaz09._:-' + 'x'.repeat(118)]) {
    assert.equal((await postRequest({}, validKey, guard, pass)).status, 201);
  }
  for (const invalidKey of ['A'.repeat(15), 'A'.repeat(129), 'A'.repeat(16) + ' ', 'A'.repeat(16) + 'é', 'A'.repeat(16) + '\n', 'A'.repeat(16) + '/']) {
    await assert.rejects(postRequest({}, invalidKey, guard, neverFetch));
  }
});
