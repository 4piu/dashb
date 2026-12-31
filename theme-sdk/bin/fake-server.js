// A stand-in for Dashb that invents its metrics, so themes can be developed and
// tested without the app, and against PCs the author doesn't own.

import { createReadStream, existsSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { WebSocketServer } from 'ws';
import { readManifest } from './manifest.js';

const SDK_FILE = fileURLToPath(new URL('../dist/index.js', import.meta.url));
const API_VERSION = 1;
const MAX_SUBSCRIPTIONS = 128;
const MIN_INTERVAL_MS = 200;
const MAX_INTERVAL_MS = 60000;
const GB = 1024 ** 3;
const MB = 1024 ** 2;

const PC = { logical: 16, physical: 8, gpu: true, helper: true, load: 0.3 };

/** Simulated PCs. */
export const SCENARIOS = {
  desktop: { ...PC, about: '16 logical cores, one GPU, every sensor' },
  'many-cores': { ...PC, logical: 64, physical: 32, about: '64 logical cores' },
  'no-gpu': { ...PC, logical: 8, physical: 4, gpu: false, about: '8 logical cores, no GPU' },
  'no-helper': { ...PC, helper: false, about: 'UAC declined: no CPU temperature, power or clock' },
  minimal: { ...PC, logical: 2, physical: 2, gpu: false, helper: false, about: '2 cores, no GPU, no helper' },
  'full-load': { ...PC, load: 1, about: 'everything at its maximum' },
  flaky: { ...PC, flaky: true, about: 'sensors that often fail to read' },
};

/** How the server treats clients. */
export const CONNECTIONS = {
  online: 'works normally',
  silent: 'connected but sends nothing, like a PC that went to sleep',
  offline: 'connections are dropped',
  full: 'refused: too many clients',
};

const MIME = {
  '.css': 'text/css',
  '.html': 'text/html; charset=utf-8',
  '.ico': 'image/x-icon',
  '.jpg': 'image/jpeg',
  '.js': 'text/javascript',
  '.json': 'application/json',
  '.mjs': 'text/javascript',
  '.png': 'image/png',
  '.svg': 'image/svg+xml',
  '.webmanifest': 'application/manifest+json',
  '.webp': 'image/webp',
  '.woff2': 'font/woff2',
};

/** Every metric in the v1 list for a scenario: name -> { unit, read } or { reason }. */
function buildMetrics(pc) {
  const metrics = new Map();
  // Slow waves plus noise look enough like real load.
  const wave = (seed, noise = 0.15) => {
    if (pc.load >= 1) {
      return 1;
    }
    const t = Date.now() / 1000;
    const base = pc.load * (1 + 0.6 * Math.sin(t / 7 + seed) + 0.4 * Math.sin(t / 2.3 + seed * 3));
    return Math.max(0, Math.min(1, base + (Math.random() - 0.5) * noise));
  };
  const flaky = (read) => () => (pc.flaky && Math.random() < 0.4 ? null : read());
  const add = (name, unit, read) => metrics.set(name, { unit, read: flaky(read) });
  const missing = (reason, ...names) => names.forEach((name) => metrics.set(name, { reason }));
  const perCore = (count, read) => () => Array.from({ length: count }, (_, i) => flaky(() => read(i))());
  const fixed = (name, unit, value) => metrics.set(name, { unit, read: () => value });

  add('cpu.utilization', '%', () => wave(0) * 100);
  add('cpu.utilization.per_core', '%', perCore(pc.logical, (i) => wave(i, 0.4) * 100));
  fixed('cpu.cores.logical', 'count', pc.logical);
  fixed('cpu.cores.physical', 'count', pc.physical);
  const sensors = {
    'cpu.temperature': ['C', () => 40 + wave(0) * 55],
    'cpu.power': ['W', () => 15 + wave(0) * 150],
    'cpu.power.per_core': ['W', perCore(pc.physical, (i) => 1 + wave(i) * 12)],
    'cpu.voltage': ['V', () => 0.9 + wave(0) * 0.4],
    'cpu.voltage.per_core': ['V', perCore(pc.physical, (i) => 0.9 + wave(i) * 0.4)],
    'cpu.clock': ['MHz', () => 1200 + wave(0) * 4000],
    'cpu.clock.per_core': ['MHz', perCore(pc.physical, (i) => 1200 + wave(i) * 4000)],
    'cpu.clock_effective': ['MHz', () => wave(0) * 5000],
    'cpu.clock_effective.per_core': ['MHz', perCore(pc.physical, (i) => wave(i) * 5000)],
  };
  for (const [name, [unit, read]] of Object.entries(sensors)) {
    if (pc.helper) {
      add(name, unit, read);
    } else {
      missing('needs_helper', name);
    }
  }

  const gpu = {
    utilization: ['%', () => wave(5) * 100],
    temperature: ['C', () => 35 + wave(5) * 50],
    power: ['W', () => 20 + wave(5) * 300],
    'power.limit': ['W', () => 320],
    clock: ['MHz', () => 210 + wave(5) * 2500],
    fan_speed: ['%', () => wave(5) * 100],
    'memory.used': ['bytes', () => (2 + wave(6, 0) * 14) * GB],
    'memory.total': ['bytes', () => 16 * GB],
    'memory.clock': ['MHz', () => 405 + wave(5) * 10000],
  };
  for (const [name, [unit, read]] of Object.entries(gpu)) {
    if (pc.gpu) {
      add(`gpu.${name}`, unit, read);
      add(`gpu[0].${name}`, unit, read);
    } else {
      missing('no_device', `gpu.${name}`);
    }
  }
  fixed('gpu.devices', 'list', pc.gpu ? [{ id: '0', name: 'Example GPU 16GB', vendor: 'other' }] : []);

  for (const [name, total, seed] of [['memory', 32 * GB, 8], ['swap', 8 * GB, 9]]) {
    const used = () => total * (pc.load >= 1 ? 1 : 0.2 + wave(seed, 0) * 0.6);
    add(`${name}.used`, 'bytes', used);
    fixed(`${name}.total`, 'bytes', total);
    add(`${name}.utilization`, '%', () => (used() / total) * 100);
  }
  add('memory.available', 'bytes', () => 32 * GB * (0.8 - wave(8, 0) * 0.6));

  const rates = [
    ['disk', 'Disk 0', ['read_rate', 'write_rate'], 3000],
    ['network', 'Ethernet 2', ['receive_rate', 'send_rate'], 110],
  ];
  for (const [component, device, names, max] of rates) {
    fixed(`${component}.devices`, 'list', [{ id: device, name: device }]);
    names.forEach((name, i) => {
      // Mostly quiet with bursts, across several orders of magnitude.
      const read = () => wave(11 + i * 4) ** 4 * max * MB;
      add(`${component}.${name}`, 'bytes/s', read);
      add(`${component}[${device}].${name}`, 'bytes/s', read);
    });
  }

  fixed('host.name', 'text', 'EXAMPLE-PC');
  fixed('host.os', 'text', 'Windows-11-Example');
  metrics.set('host.uptime', { unit: 's', read: () => Math.floor(process.uptime()) + 86400 });
  return metrics;
}

/** The names of all metrics, without the ones for single devices. */
export function knownMetrics() {
  return [...buildMetrics(PC).keys()].filter((name) => !name.includes('['));
}

function declares(theme, metric) {
  const plain = metric.replace(/\[.*\]/, '');
  const patterns = [...(theme.metrics?.required ?? []), ...(theme.metrics?.optional ?? [])];
  return patterns.some((pattern) =>
    pattern.endsWith('*')
      ? [metric, plain].some((name) => name.startsWith(pattern.slice(0, -1)))
      : pattern === metric || pattern === plain,
  );
}

/**
 * Start a fake Dashb server. With `themeDir`, also serves that folder at
 * /theme/<id>/, using the id in its theme.json. Throws if that file breaks the rules.
 */
export async function startFakeServer({
  host = '127.0.0.1',
  port = 0,
  scenario = 'desktop',
  connection = 'online',
  themeDir,
  log = () => {},
} = {}) {
  let theme = themeDir ? readManifest(themeDir) : null;
  /** Pick up changes to theme.json. */
  const reloadTheme = () => {
    try {
      // The id is in the address this runs at, so a new one has to wait for a restart.
      theme = { ...readManifest(themeDir), id: theme.id };
    } catch (error) {
      log(error.message);
    }
  };
  let metrics;
  const sessions = new Set();
  const undeclared = new Set();

  const set = (next) => {
    if (next.scenario !== undefined) {
      if (!Object.hasOwn(SCENARIOS, next.scenario)) {
        throw new Error(`Unknown scenario "${next.scenario}". Use: ${Object.keys(SCENARIOS).join(', ')}`);
      }
      scenario = next.scenario;
      metrics = buildMetrics(SCENARIOS[scenario]);
      sessions.forEach((session) => session.sendInfo());
    }
    if (next.connection !== undefined) {
      if (!Object.hasOwn(CONNECTIONS, next.connection)) {
        throw new Error(`Unknown connection "${next.connection}". Use: ${Object.keys(CONNECTIONS).join(', ')}`);
      }
      connection = next.connection;
      if (connection === 'offline' || connection === 'full') {
        sessions.forEach((session) => session.socket.terminate());
      }
    }
  };
  set({ scenario, connection });

  const http = createServer((request, response) => {
    const reply = (code, type, body) => {
      response.writeHead(code, { 'content-type': type, 'cache-control': 'no-store' });
      response.end(body);
    };
    const file = (path) => {
      if (!existsSync(path) || !statSync(path).isFile()) {
        reply(404, 'text/plain', 'Not found');
        return;
      }
      response.writeHead(200, {
        'content-type': MIME[extname(path).toLowerCase()] ?? 'application/octet-stream',
        'cache-control': 'no-store',
      });
      createReadStream(path)
        .on('error', () => response.destroy())
        .pipe(response);
    };
    let url;
    try {
      url = new URL(request.url, 'http://localhost');
    } catch {
      reply(400, 'text/plain', 'Bad address');
      return;
    }

    if (url.pathname === '/') {
      reply(200, MIME['.html'], controlPage());
    } else if (url.pathname === '/set' && request.method === 'POST') {
      try {
        set(Object.fromEntries(url.searchParams));
        response.writeHead(303, { location: '/' }).end();
      } catch (error) {
        reply(400, 'text/plain', error.message);
      }
    } else if (url.pathname === '/sdk/v1.js') {
      file(SDK_FILE);
    } else if (theme && url.pathname.startsWith(`/theme/${theme.id}/`)) {
      const root = resolve(themeDir);
      let relative;
      try {
        relative = decodeURIComponent(url.pathname.slice(`/theme/${theme.id}/`.length));
      } catch {
        reply(400, 'text/plain', 'Bad path');
        return;
      }
      if (!relative || relative === (theme.entry || 'index.html')) {
        reloadTheme();
      }
      const path = resolve(root, relative || theme.entry || 'index.html');
      if (path.startsWith(root + sep)) {
        file(path);
      } else {
        reply(404, 'text/plain', 'Not found');
      }
    } else {
      reply(404, 'text/plain', 'Not found');
    }
  });

  const controlPage = () => {
    const group = (key, options, current) =>
      Object.entries(options)
        .map(
          ([name, about]) =>
            `<form method="post" action="/set?${key}=${name}"><button${name === current ? ' class="on"' : ''}>${name}</button> ${about}</form>`,
        )
        .join('');
    const pcs = Object.fromEntries(Object.entries(SCENARIOS).map(([name, { about }]) => [name, about]));
    return `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Fake Dashb</title><style>body{font:16px system-ui;margin:2rem;max-width:44rem}form{margin:.4rem 0}
button{font:inherit;min-width:8rem;padding:.3rem}.on{font-weight:700;outline:2px solid #257de0}</style>
<h1>Fake Dashb server</h1>
${theme ? `<p><a href="/theme/${theme.id}/" target="_blank">Open the theme</a> in another tab, then change things here.</p>` : ''}
<h2>PC</h2>${group('scenario', pcs, scenario)}
<h2>Connection</h2>${group('connection', CONNECTIONS, connection)}`;
  };

  const sockets = new WebSocketServer({ server: http, path: '/ws' });
  // It repeats the errors of `http`, which are handled below, and would crash without this.
  sockets.on('error', () => {});
  sockets.on('connection', (socket) => {
    /** What this client is subscribed to: metric -> { timer, interval }. */
    const timers = new Map();
    let greeted = false;
    const send = (message) => {
      if (connection !== 'silent' && socket.readyState === socket.OPEN) {
        socket.send(JSON.stringify({ ts_ms: Date.now(), ...message }));
      }
    };
    const refuse = (code, message, closeCode) => {
      send({ type: 'refused', code, message });
      socket.close(closeCode, message);
    };
    if (connection === 'offline') {
      socket.terminate();
      return;
    }
    if (connection === 'full') {
      refuse('too_many_clients', 'Too many clients connected (limit: 5)', 1013);
      return;
    }

    const value = (metric) => {
      const { unit, read } = metrics.get(metric);
      return { metric, value: read(), unit };
    };
    const has = (metric) => Boolean(metrics.get(metric)?.read);
    const checkDeclared = (metric) => {
      if (theme && typeof metric === 'string' && !undeclared.has(metric) && !declares(theme, metric)) {
        undeclared.add(metric);
        log(`"${metric}" is used but not declared in theme.json`);
      }
    };
    const stop = (metric) => {
      clearInterval(timers.get(metric)?.timer);
      return timers.delete(metric);
    };
    const start = (metric, interval) => {
      const previous = timers.get(metric)?.interval;
      if (interval === previous) {
        return;
      }
      stop(metric);
      const sample = () => send({ type: 'sample', values: [value(metric)] });
      const timer = setInterval(sample, interval);
      timers.set(metric, { timer, interval });
      // Like Dashb, sample at once only if this is new or faster.
      if (previous === undefined || interval < previous) {
        setImmediate(() => timers.get(metric)?.timer === timer && sample());
      }
    };
    const session = {
      socket,
      timers,
      sendInfo() {
        if (!greeted) {
          return;
        }
        [...timers.keys()].filter((metric) => !has(metric)).forEach(stop);
        const all = [...metrics];
        send({
          type: 'server_info',
          metrics: all.filter(([, m]) => m.read).map(([metric, { unit }]) => ({ metric, unit })),
          unavailable: all.filter(([, m]) => m.reason).map(([metric, { reason }]) => ({ metric, reason })),
        });
      },
    };
    sessions.add(session);
    socket.on('close', () => {
      [...timers.keys()].forEach(stop);
      sessions.delete(session);
    });
    socket.on('error', () => {});

    socket.on('message', (data) => {
      let message;
      try {
        message = JSON.parse(String(data));
      } catch {
        message = null;
      }
      if (!message || typeof message !== 'object' || Array.isArray(message)) {
        send({ type: 'error', code: 'invalid_json', message: 'Expected a JSON object' });
        return;
      }
      const { type, id, metrics: names = [], subscriptions = [] } = message;
      const invalid = (text, code = 'invalid_request') =>
        send({ type: 'error', id, code, message: text });
      if (!greeted && type !== 'hello') {
        send({ type: 'error', id, code: 'hello_required', message: 'Send hello first' });
      } else if (type === 'hello') {
        if (message.api_version !== API_VERSION) {
          refuse('unsupported_api', `API version ${message.api_version} is not supported`, 1002);
          return;
        }
        greeted = true;
        send({ type: 'welcome', id, api_version: API_VERSION, server: { name: 'fake-dashb' } });
        session.sendInfo();
      } else if (type === 'ping') {
        send({ type: 'pong', id });
      } else if ((type === 'query' || type === 'unsubscribe') && !Array.isArray(names)) {
        invalid('metrics must be a list');
      } else if (type === 'subscribe' && !Array.isArray(subscriptions)) {
        invalid('subscriptions must be a list');
      } else if (type === 'subscribe' && subscriptions.length > MAX_SUBSCRIPTIONS) {
        invalid('subscription count exceeds limit', 'too_many_subscriptions');
      } else if (type === 'query') {
        names.forEach(checkDeclared);
        send({
          type: 'query_result',
          id,
          values: names.filter(has).map(value),
          rejected: names
            .filter((metric) => !has(metric))
            .map((metric) => ({ metric, reason: 'not_available' })),
        });
      } else if (type === 'subscribe') {
        const accepted = [];
        const rejected = [];
        for (const subscription of subscriptions) {
          const { metric, interval_ms = MIN_INTERVAL_MS } = subscription ?? {};
          checkDeclared(metric);
          if (!has(metric)) {
            rejected.push({ metric: metric ?? subscription, reason: 'not_available' });
          } else if (typeof interval_ms !== 'number' || interval_ms <= 0) {
            rejected.push({ metric, reason: 'invalid_interval' });
          } else {
            const interval = Math.trunc(
              Math.max(MIN_INTERVAL_MS, Math.min(MAX_INTERVAL_MS, interval_ms)),
            );
            accepted.push({ metric, interval_ms: interval });
            start(metric, interval);
          }
        }
        send({ type: 'subscribed', id, accepted, rejected });
      } else if (type === 'unsubscribe') {
        send({ type: 'unsubscribed', id, removed: names.filter(stop) });
      } else {
        send({ type: 'error', id, code: 'unknown_type', message: `Unknown message type: ${type}` });
      }
    });
  });

  await new Promise((done, fail) => {
    http.once('error', fail);
    http.listen(port, host, done);
  });
  const actualPort = http.address().port;
  const origin = `http://${host === '0.0.0.0' ? 'localhost' : host}:${actualPort}`;
  return {
    origin,
    wsUrl: `${origin.replace('http', 'ws')}/ws`,
    themeUrl: theme ? `${origin}/theme/${theme.id}/` : null,
    /** Change the simulated PC or connection while clients are connected. */
    set,
    /** Metrics each connected client is subscribed to. */
    subscriptions: () => [...sessions].map((session) => [...session.timers.keys()].sort()),
    async close() {
      sessions.forEach((session) => session.socket.terminate());
      sockets.close();
      http.closeAllConnections?.();
      await new Promise((done) => http.close(done));
    },
  };
}
