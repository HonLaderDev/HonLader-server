// Bundle only the upstream Umami routes used on a node. No admin UI or generic proxy.
import { control } from 'hl-control';
import { createServer } from 'node:http';
import { readFileSync } from 'node:fs';
import { timingSafeEqual } from 'node:crypto';
import { isIP } from 'node:net';
import { POST as send } from '@/app/api/send/route';
import { GET as stats } from '@/app/api/websites/[websiteId]/stats/route';
import { GET as series } from '@/app/api/websites/[websiteId]/stats/series/route';
import { GET as metrics } from '@/app/api/websites/[websiteId]/metrics/route';
import { GET as expanded } from '@/app/api/websites/[websiteId]/metrics/expanded/route';
import prisma from '@/lib/prisma';
import { hashPassword, hasDefaultPassword } from '@/lib/password';
import { hashApiKey, getApiKeyPrefix } from '@/lib/api-key';

const config = JSON.parse(readFileSync(process.env.HL_NODE_CONFIG, 'utf8'));
const { sites, token, owner, password } = config;
const db = prisma.client;
const keyHash = hashApiKey(token);
if (process.argv.includes('--init')) {
  const hash = await hashPassword(password);
  await db.$transaction(async (tx) => {
    // The managed database is dedicated to this node. Retire the factory login once.
    const seed = await tx.user.findUnique({
      where: { id: '41e2b680-648e-4b09-bcd7-3e2b10c06264' },
    });
    if (hasDefaultPassword(seed))
      await tx.user.update({
        where: { id: seed.id },
        data: { password: hash, deletedAt: new Date() },
      });
    await tx.user.upsert({
      where: { id: owner },
      update: {},
      create: {
        id: owner,
        username: 'honlader-node',
        role: 'user',
        password: hash,
      },
    });
    await tx.apiKey.upsert({
      where: { keyHash },
      update: {},
      create: {
        id: crypto.randomUUID(),
        userId: owner,
        name: 'node-reader',
        keyHash,
        keyPrefix: getApiKeyPrefix(token),
      },
    });
    for (const site of sites) {
      const { id, name, domain } = site;
      const row = await tx.website.upsert({
        where: { id },
        update: { name, domain },
        create: { id, userId: owner, createdBy: owner, name, domain },
      });
      if (row.userId !== owner || row.deletedAt)
        throw Error('site ownership mismatch');
    }
  });
  await db.$disconnect();
  process.exit(0);
}
const manage = control(config, process.env.HL_NODE_CONFIG, db);
const endpoints = {
  stats: stats,
  'stats/series': series,
  metrics: metrics,
  'metrics/expanded': expanded,
};
const secret = Buffer.from('Bearer ' + token);
const windows = new Map();
setInterval(() => windows.clear(), 60000).unref();
async function serve(req, res) {
  const done = (code, data = '') => {
    res.writeHead(code, {
      'Cache-Control': 'no-store',
      'Content-Type': 'application/json',
    });
    res.end(data);
  };
  if (req.url.startsWith('/_hl/node/')) return manage(req, done);
  const url = new URL(req.url, 'http://localhost');
  if (req.method === 'GET' && url.pathname === '/healthz') {
    await db.$queryRawUnsafe('SELECT 1');
    return done(200, '{"ok":true}');
  }
  if (req.method === 'POST' && req.url === '/_hl/analytics/view') {
    const ip = req.headers['x-hl-ip'] || req.socket.remoteAddress;
    if (!isIP(ip) || req.headers['content-type'] !== 'application/json')
      return done(400);
    if ((windows.get(ip) || 0) >= 600 || windows.size >= 50000)
      return done(429);
    windows.set(ip, (windows.get(ip) || 0) + 1);
    let text = '';
    for await (const chunk of req) {
      text += chunk;
      if (text.length > 512) return done(413);
    }
    let event;
    try {
      event = JSON.parse(text);
    } catch {
      return done(400);
    }
    const site = config.sites.find((s) => s.key === event?.site);
    if (!site || site.paused || !site.origins.includes(req.headers.origin)) return done(403);
    if (
      typeof event.page !== 'string' ||
      !site.pages.includes(event.page) ||
      Object.keys(event).length !== 2
    )
      return done(400);
    const payload = {
      website: site.id,
      hostname: site.domain,
      url: '/' + event.page,
      ip,
    };
    const response = await send(
      new Request('http://localhost/api/send', {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          'user-agent': (req.headers['user-agent'] || '').slice(0, 512),
        },
        body: JSON.stringify({ type: 'event', payload }),
      }),
    );
    return done(response.ok ? 204 : response.status);
  }
  const match = url.pathname.match(
    /^\/api\/websites\/([a-f0-9-]{36})\/(stats|stats\/series|metrics|metrics\/expanded)$/,
  );
  if (req.method !== 'GET' || !match) return done(404);
  const auth = Buffer.from(req.headers.authorization || '');
  if (auth.length !== secret.length || !timingSafeEqual(auth, secret))
    return done(401);
  const [, websiteId, action] = match;
  if (!config.sites.some((site) => site.id === websiteId)) return done(404);
  for (const key of url.searchParams.keys())
    if (
      !['startAt', 'endAt', 'timezone', 'unit', 'type', 'limit'].includes(key)
    )
      return done(400);
  if (
    action.startsWith('metrics') &&
    !['device', 'path'].includes(url.searchParams.get('type'))
  )
    return done(400);
  const result = await endpoints[action](
    new Request(url, { headers: { authorization: req.headers.authorization } }),
    { params: Promise.resolve({ websiteId }) },
  );
  if (!result.ok) return done(result.status);
  done(200, await result.text());
}
createServer({ requestTimeout: 5000 }, (req, res) =>
  serve(req, res).catch(() => {
    res.writeHead(503);
    res.end();
  }),
).listen(Number(process.env.PORT), '127.0.0.1', () =>
  console.log('Umami node ready'),
);
