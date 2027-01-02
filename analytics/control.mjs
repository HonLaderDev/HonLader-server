import { randomUUID, timingSafeEqual } from 'node:crypto';
import { readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

const alias = /^[a-z][a-z0-9_-]{0,63}$/;
const validOrigin = (origin) => {
  try {
    return typeof origin === 'string' && /^https?:\/\/[a-zA-Z0-9.:-]+$/.test(origin)
      && new URL(origin).origin === origin;
  } catch { return false; }
};
const list = (a, max, check) => Array.isArray(a) && a.length > 0 && a.length <= max
  && new Set(a).size === a.length && a.every(check);

export function validSite(s) {
  return !!s && typeof s.key === 'string' && alias.test(s.key)
    && !['login', 'console', 'account', 'constructor', 'prototype'].includes(s.key)
    && typeof s.orgId === 'string' && /^[0-9]{1,64}$/.test(s.orgId)
    && typeof s.name === 'string' && s.name.trim().length > 0 && s.name.length <= 120
    && typeof s.paused === 'boolean'
    && list(s.origins, 32, validOrigin)
    && list(s.pages, 200, p => typeof p === 'string' && alias.test(p));
}

function authorized(header, key) {
  if (!key) return false;
  const actual = Buffer.from(header || '');
  const expected = Buffer.from('Bearer ' + key);
  return actual.length === expected.length && timingSafeEqual(actual, expected);
}

// Management routes are never mounted on the browser collection endpoint.
export function control(config, file, db) {
  const pairFile = join(dirname(file), 'analytics-pair.json');
  const manifest = () => ({
    id: config.nodeId, name: config.nodeName,
    sites: config.sites.map(({ id, key, name, orgId, origins, pages, managed, paused }) =>
      ({ id, key, name, orgId, origins, pages, managed, paused })),
  });
  let writing = false;
  return async (req, done) => {
    const auth = req.headers.authorization;
    if (req.url === '/_hl/node/pair' && req.method === 'POST') {
      let pair;
      try { pair = JSON.parse(readFileSync(pairFile, 'utf8')); } catch { return done(403); }
      if (!(pair.expires > Date.now() / 1000) || !authorized(auth, pair.code)) return done(403);
      // No await between checking and consuming the one-time code.
      unlinkSync(pairFile);
      return done(200, JSON.stringify({ ...manifest(), token: config.token, manager: config.manager }));
    }
    if (!authorized(auth, config.manager)) return done(403);
    if (req.url === '/_hl/node/sites' && req.method === 'GET') {
      await db.$queryRawUnsafe('SELECT 1');
      return done(200, JSON.stringify(manifest()));
    }
    if (req.url !== '/_hl/node/sites' || !['POST', 'PUT'].includes(req.method)) return done(404);
    let text = '';
    req.setEncoding('utf8');
    for await (const chunk of req) {
      text += chunk;
      if (text.length > 65536) return done(413);
    }
    let input;
    try { input = JSON.parse(text); } catch { return done(400); }
    if (!validSite(input)) return done(400);
    const { key, orgId, origins, pages, paused } = input;
    const old = config.sites.find(s => s.key === key);
    if (writing || (req.method === 'POST'
      ? old || Object.hasOwn(config.ids, key)
      : !old?.managed || old.orgId !== orgId || old.id !== input.id)) return done(409);
    const id = old?.id || randomUUID();
    const site = { key, name: input.name.trim(), orgId, origins, pages, paused, managed: true, id,
      domain: new URL(origins[0]).hostname };
    const sites = old ? config.sites.map(s => s === old ? site : s) : [...config.sites, site];
    const next = { ...config, sites, managedSites: sites.filter(s => s.managed),
      ids: { ...config.ids, [key]: id }, siteOwners: { ...config.siteOwners, [key]: orgId } };
    writing = true;
    try {
      const { name, domain } = site;
      const row = await db.website.upsert({ where: { id }, update: { name, domain },
        create: { id, userId: config.owner, createdBy: config.owner, name, domain } });
      if (row.userId !== config.owner || row.deletedAt) return done(409);
      const tmp = file + '.' + randomUUID();
      writeFileSync(tmp, JSON.stringify(next), { mode: 0o600, flag: 'wx' });
      renameSync(tmp, file);
      Object.assign(config, next);
      return done(200, JSON.stringify(manifest()));
    } finally {
      writing = false;
    }
  };
}
