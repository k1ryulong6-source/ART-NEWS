const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const load = () => import(pathToFileURL(path.join(__dirname, '../cloudflare/trigger/worker.js')).href);

function fakeFetch(active) {
  const calls = [];
  const fetch = async (url, init = {}) => {
    calls.push({ url, method: init.method || 'GET', body: init.body, auth: init.headers.Authorization });
    if (url.includes('/dispatches')) return { ok: true, status: 204 };
    const workflow = url.match(/workflows\/([^/]+)\/runs/)[1];
    const runs = Array.from({ length: active[workflow] || 0 }, () => ({ status: 'in_progress' }));
    runs.push({ status: 'completed' });
    return { ok: true, status: 200, json: async () => ({ workflow_runs: runs }) };
  };
  return { fetch, calls };
}

test('each cron starts only its own workflow on main', async () => {
  const worker = await load();
  const { fetch, calls } = fakeFetch({});
  globalThis.fetch = fetch;
  const env = { GITHUB_TOKEN: 'token' };
  assert.equal((await worker.trigger(env, '15 */2 * * *')).result, 'dispatched');
  assert.equal((await worker.trigger(env, '5,35 * * * *')).result, 'dispatched');
  const posts = calls.filter((c) => c.method === 'POST');
  assert.deepEqual(posts.map((c) => c.url.split('/workflows/')[1]), ['refresh.yml/dispatches', 'autotranslate.yml/dispatches']);
  assert.ok(posts.every((c) => c.url.startsWith('https://api.github.com/repos/k1ryulong6-source/ART-NEWS/')));
  assert.ok(posts.every((c) => JSON.parse(c.body).ref === 'main'));
  assert.ok(calls.every((c) => c.auth === 'Bearer token'));
});

test('a start that would only queue behind a running one is skipped', async () => {
  const worker = await load();
  let fake = fakeFetch({ 'refresh.yml': 1 });
  globalThis.fetch = fake.fetch;
  assert.equal((await worker.trigger({ GITHUB_TOKEN: 't' }, '5,35 * * * *')).result, 'skipped_already_running');
  assert.equal((await worker.trigger({ GITHUB_TOKEN: 't' }, '15 */2 * * *')).result, 'skipped_already_running');
  fake = fakeFetch({ 'autotranslate.yml': 1 });
  globalThis.fetch = fake.fetch;
  assert.equal((await worker.trigger({ GITHUB_TOKEN: 't' }, '5,35 * * * *')).result, 'skipped_already_running');
  assert.equal((await worker.trigger({ GITHUB_TOKEN: 't' }, '15 */2 * * *')).result, 'dispatched');
  assert.equal(fake.calls.filter((c) => c.method === 'POST').length, 1);
});

test('unknown schedule and missing secret never dispatch', async () => {
  const worker = await load();
  const { fetch, calls } = fakeFetch({});
  globalThis.fetch = fetch;
  assert.equal((await worker.trigger({ GITHUB_TOKEN: 't' }, '0 0 * * *')).result, 'unknown_schedule');
  await assert.rejects(worker.trigger({}, '15 */2 * * *'), /GITHUB_TOKEN/);
  assert.equal(calls.length, 0);
});

test('worker crons match the GitHub schedules they stand in for', async () => {
  const fs = require('node:fs');
  const worker = await load();
  for (const [cron, workflow] of Object.entries(worker.SCHEDULES)) {
    const yml = fs.readFileSync(path.join(__dirname, '../.github/workflows', workflow), 'utf8');
    assert.ok(yml.includes(`cron: '${cron}'`), workflow);
    assert.ok(yml.includes('workflow_dispatch'), workflow);
  }
  const toml = fs.readFileSync(path.join(__dirname, '../cloudflare/trigger/wrangler.toml'), 'utf8');
  for (const cron of Object.keys(worker.SCHEDULES)) assert.ok(toml.includes(`"${cron}"`));
});
