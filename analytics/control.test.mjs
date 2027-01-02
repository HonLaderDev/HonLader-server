import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Readable } from 'node:stream';
import { control, validSite } from './control.mjs';

const site = { name: '商城', key: 'store', orgId: '22', pages: ['home'], origins: ['https://shop.example.org'], paused: false };
test('reject bad origins, aliases and built-in keys', () => {
  assert.ok(validSite(site));
  for (const fields of [{ origins: ['https://shop.example.org/path'] }, { origins: ['*'] },
    { key: 'login' }, { pages: ['a?a=b'] }, { orgId: '' }, { pages: [] }]) {
    assert.equal(validSite({ ...site, ...fields }), false);
  }
});
test('pair once, save immediately, protect owner and retain the website ID', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'hl-node-'));
  t.after(() => rmSync(dir, { recursive: true }));
  const file = join(dir, 'umami.json');
  const config = { nodeId: 'east', nodeName: 'East', owner: 'user', manager: 'manager', token: 'reader',
    ids: {}, sites: [], siteOwners: {} };
  const db = { website: { upsert: async ({ create }) => create }, $queryRawUnsafe: async () => [] };
  const run = control(config, file, db);
  const call = (method, route, key, payload) => run(Object.assign(Readable.from([JSON.stringify(payload ?? {})]),
    { method, url: '/_hl/node/' + route, headers: { authorization: 'Bearer ' + key } }),
    (status, data) => ({ status, data: data && JSON.parse(data) }));
  const pair = join(dir, 'analytics-pair.json');
  writeFileSync(pair, JSON.stringify({ code: 'test', expires: 1 }));
  assert.equal((await call('POST', 'pair', 'test')).status, 403);
  writeFileSync(pair, JSON.stringify({ code: 'test', expires: Date.now() / 1000 + 60 }));
  assert.equal((await call('POST', 'pair', 'test')).data.id, 'east');
  assert.equal((await call('POST', 'pair', 'test')).status, 403);
  assert.equal((await call('POST', 'sites', 'reader', site)).status, 403);
  const first = (await call('POST', 'sites', 'manager', site)).data;
  assert.equal(first.manager, undefined);
  assert.equal(first.token, undefined);
  assert.equal(first.sites[0].name, site.name);
  assert.equal((await call('POST', 'sites', 'manager', site)).status, 409);
  const id = first.sites[0].id;
  assert.equal((await call('PUT', 'sites', 'manager', { ...site, id, orgId: '23' })).status, 409);
  assert.equal((await call('PUT', 'sites', 'manager', { ...site, id, paused: true })).status, 200);
  const state = JSON.parse(readFileSync(file));
  assert.equal(state.managedSites[0].id, id);
  assert.equal(state.sites[0].paused, true);
  assert.equal(statSync(file).mode & 0o777, 0o600);
});
