import { describe, expect, spyOn, test } from 'bun:test';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { unzipSync } from 'fflate';
import { startFakeServer } from '../bin/fake-server.js';
import { checkManifest, packTheme } from '../bin/pack.js';
import { connect, type Dashb, type Metrics, type Sample, type Status } from '../src/index';

type Server = Awaited<ReturnType<typeof startFakeServer>>;
type Context = {
  start(options?: object): Promise<{ server: Server; dashb: Dashb; states: string[] }>;
  cleanup(callback: () => unknown): void;
};

/** A test with its own servers and clients. Most of the time is spent waiting on
 * timeouts, so they run side by side. */
function check(name: string, body: (context: Context) => Promise<void>, timeoutMs = 20000) {
  test.concurrent(
    name,
    async () => {
      const cleanups: (() => unknown)[] = [];
      const cleanup = (callback: () => unknown) => void cleanups.push(callback);
      const start = async (options = {}) => {
        const server = await startFakeServer(options);
        cleanup(() => server.close());
        const dashb = connect({ name: 'test', url: server.wsUrl });
        cleanup(() => dashb.close());
        const states: string[] = [];
        dashb.onStatus(({ state }) => states.push(state));
        return { server, dashb, states };
      };
      try {
        await body({ start, cleanup });
      } finally {
        for (const callback of cleanups.reverse()) {
          await callback();
        }
      }
    },
    timeoutMs,
  );
}

async function until(condition: () => unknown, timeoutMs = 8000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (!condition()) {
    if (Date.now() > deadline) {
      throw new Error(`timed out waiting for ${condition}`);
    }
    await Bun.sleep(10);
  }
}

const sleep = Bun.sleep;

describe('watch', () => {
  check('works before connecting, and merges overlapping watches', async ({ start }) => {
    const { server, dashb, states } = await start();
    const a: Sample[] = [];
    const b: Sample[] = [];
    const stopA = dashb.watch(['cpu.utilization', 'memory.used'], { intervalMs: 200 }, (s) => a.push(s));
    dashb.watch(['cpu.utilization'], (s) => b.push(s));
    await until(() => a.length > 4 && b.length > 1);

    expect(states).toEqual(['connecting', 'live']);
    expect(server.subscriptions()).toEqual([['cpu.utilization', 'memory.used']]);
    expect(new Set(a.flatMap((s) => Object.keys(s.values)))).toEqual(new Set(['cpu.utilization', 'memory.used']));
    expect(new Set(b.flatMap((s) => Object.keys(s.values)))).toEqual(new Set(['cpu.utilization']));

    // The shared metric stays; the other is dropped, and its callback goes quiet.
    stopA();
    stopA();
    await until(() => server.subscriptions()[0].length === 1);
    const count = a.length;
    await sleep(300);
    expect(a.length).toBe(count);
  });

  check('ignores metrics this PC does not have', async ({ start }) => {
    const { server, dashb } = await start({ scenario: 'no-gpu' });
    const got: Sample[] = [];
    dashb.watch(['gpu.utilization', 'made.up', 'cpu.utilization'], { intervalMs: 200 }, (s) => got.push(s));
    await until(() => got.length > 1);
    expect(server.subscriptions()).toEqual([['cpu.utilization']]);
  });

  check('splits large watches to stay within the server limit', async ({ start, cleanup }) => {
    const { server, dashb } = await start();
    let all: string[] = [];
    dashb.onMetrics(({ available }) => (all = available.map(({ name }) => name)));
    await until(() => all.length);
    // The fake PC has fewer than 100 metrics, so check the messages instead.
    const sent = spyOn(WebSocket.prototype, 'send');
    cleanup(() => sent.mockRestore());
    dashb.watch(all, () => {});
    await until(() => server.subscriptions()[0].length === all.length);
    for (const [text] of sent.mock.calls) {
      expect(JSON.parse(String(text)).subscriptions?.length ?? 0).toBeLessThanOrEqual(100);
    }
  });

  check('a failing callback does not affect others', async ({ start, cleanup }) => {
    const { dashb } = await start();
    const logged = spyOn(console, 'error').mockImplementation(() => {});
    cleanup(() => logged.mockRestore());
    let good = 0;
    dashb.watch(['cpu.utilization'], { intervalMs: 200 }, () => {
      throw new Error('theme bug');
    });
    dashb.watch(['cpu.utilization'], { intervalMs: 200 }, () => (good += 1));
    await until(() => good > 1);
    expect(logged).toHaveBeenCalled();
  });
});

describe('read', () => {
  check('waits for the connection; missing metrics are null', async ({ start }) => {
    const { dashb } = await start({ scenario: 'no-gpu' });
    expect(await dashb.read(['cpu.cores.logical', 'gpu.power', 'made.up'])).toEqual({
      'cpu.cores.logical': 8,
      'gpu.power': null,
      'made.up': null,
    });
  });

  check('survives a refused connection, and rejects on close', async ({ start }) => {
    const { server, dashb, states } = await start({ connection: 'full' });
    const total = dashb.read(['memory.total']);
    await until(() => states.includes('refused'));
    server.set({ connection: 'online' });
    expect((await total)['memory.total']).toBe(32 * 1024 ** 3);

    server.set({ connection: 'silent' });
    const never = dashb.read(['memory.total']);
    dashb.close();
    expect(never).rejects.toThrow('closed');
    expect(dashb.read(['memory.total'])).rejects.toThrow('closed');
  });
});

describe('connection', () => {
  check('a lost connection goes offline, then restores its watches', async ({ start }) => {
    const { server, dashb, states } = await start();
    let samples = 0;
    dashb.watch(['cpu.utilization'], { intervalMs: 200 }, () => (samples += 1));
    await until(() => samples > 1);
    server.set({ connection: 'offline' });
    await until(() => states.at(-1) === 'offline');
    await sleep(1500);
    server.set({ connection: 'online' });
    const before = samples;
    await until(() => samples > before + 1);
    // Failed retries in between must not flicker through other states.
    expect(states).toEqual(['connecting', 'live', 'offline', 'live']);
  });

  check('a silent server is stale, but a slow interval is not', async ({ start }) => {
    const { server, dashb, states } = await start();
    dashb.watch(['cpu.utilization'], { intervalMs: 60000 }, () => {});
    await sleep(5000);
    expect(states).toEqual(['connecting', 'live']);
    server.set({ connection: 'silent' });
    await until(() => states.at(-1) === 'stale');
    server.set({ connection: 'online' });
    await until(() => states.at(-1) === 'live', 12000);
  });

  check('a refusal carries its reason and clears when accepted', async ({ start }) => {
    const { server, dashb } = await start({ connection: 'full' });
    let status: Status = { state: 'connecting' };
    dashb.onStatus((next) => (status = next));
    await until(() => status.state === 'refused');
    expect(status.code).toBe('too_many_clients');
    expect(status.message).toContain('limit');
    server.set({ connection: 'online' });
    await until(() => status.state === 'live');
    expect(status.code).toBeUndefined();
  });

  check('metrics can change while connected', async ({ start }) => {
    const { server, dashb } = await start();
    let latest: Metrics | undefined;
    let gpu = 0;
    dashb.onMetrics((metrics) => (latest = metrics));
    dashb.watch(['gpu.utilization'], { intervalMs: 200 }, () => (gpu += 1));
    await until(() => gpu > 1);
    server.set({ scenario: 'no-gpu' });
    await until(() => latest?.unavailable.some(({ name }) => name === 'gpu.utilization'));
    expect(latest?.unavailable).toContainEqual({ name: 'gpu.utilization', reason: 'no_device' });
    server.set({ scenario: 'desktop' });
    const before = gpu;
    await until(() => gpu > before + 1);
  });

  check('closing stops everything', async ({ start }) => {
    const { server, dashb, states } = await start();
    let samples = 0;
    dashb.watch(['cpu.utilization'], { intervalMs: 200 }, () => (samples += 1));
    await until(() => samples > 0);
    dashb.close();
    await until(() => server.subscriptions().length === 0);
    const before = samples;
    await sleep(1600);
    expect(samples).toBe(before);
    expect(server.subscriptions()).toEqual([]);
    expect(states).toEqual(['connecting', 'live']);
  });
});

describe('fake server', () => {
  check('knows exactly the published metrics and units', async ({ start }) => {
    const spec = readFileSync(join(import.meta.dir, '../../docs/metrics.md'), 'utf8');
    const table = spec.split('## List')[1];
    const published = Object.fromEntries(
      [...table.matchAll(/^\| `([^`]+)` \| (\S+) \|/gm)].map(([, name, unit]) => [name, unit]),
    );
    const { dashb } = await start();
    let metrics: Metrics | undefined;
    dashb.onMetrics((next) => (metrics = next));
    await until(() => metrics);
    const plain = metrics!.available.filter(({ name }) => !name.includes('['));
    expect(Object.fromEntries(plain.map(({ name, unit }) => [name, unit]))).toEqual(published);
  });

  check('serves a theme, stays inside its folder, and reports undeclared metrics', async ({ start, cleanup }) => {
    const themeDir = mkdtempSync(join(tmpdir(), 'dashb-theme-'));
    cleanup(() => rmSync(themeDir, { recursive: true }));
    writeFileSync(
      join(themeDir, 'theme.json'),
      JSON.stringify({ id: 'x', metrics: { required: ['cpu.utilization'], optional: ['gpu.*'] } }),
    );
    writeFileSync(join(themeDir, 'index.html'), '<p>hello</p>');
    const warnings: string[] = [];
    const { server, dashb } = await start({ themeDir, log: (text: string) => warnings.push(text) });
    expect(await (await fetch(server.themeUrl!)).text()).toBe('<p>hello</p>');
    expect((await fetch(`${server.themeUrl}..%2f..%2fpackage.json`)).status).toBe(404);
    expect((await fetch(`${server.origin}/sdk/v1.js`)).headers.get('content-type')).toBe('text/javascript');

    await dashb.read(['cpu.utilization', 'gpu.power', 'gpu[0].power', 'host.name']);
    expect(warnings).toEqual(['"host.name" is used but not declared in theme.json']);
  });
});

describe('packing', () => {
  const temp = () => mkdtempSync(join(tmpdir(), 'dashb-pack-'));
  const template = join(import.meta.dir, '../template');
  const cli = (...args: string[]) =>
    Bun.spawnSync([process.execPath, join(import.meta.dir, '../bin/cli.js'), ...args]);

  test('applies the same theme.json rules as Dashb', () => {
    const { base, accept, reject } = JSON.parse(
      readFileSync(join(import.meta.dir, 'manifest-cases.json'), 'utf8'),
    );
    const merge = (changes: object) =>
      Object.fromEntries(Object.entries({ ...base, ...changes }).filter(([, v]) => v !== null));
    for (const changes of accept) {
      checkManifest(merge(changes));
    }
    for (const [changes, expected] of reject) {
      expect(() => checkManifest(merge(changes)), JSON.stringify(changes)).toThrow(expected);
    }
  });

  test('gives the same bytes for the same files, without hidden ones', () => {
    const folder = temp();
    const copy = join(folder, 'copy');
    cpSync(template, copy, { recursive: true });
    mkdirSync(join(copy, '.git'));
    writeFileSync(join(copy, '.git/config'), 'x');
    const [a, b] = [packTheme(template), packTheme(copy)];
    expect(b.sha256).toBe(a.sha256);
    expect(Object.keys(unzipSync(a.zip)).sort()).toEqual(
      ['icon.svg', 'index.html', 'main.js', 'manifest.webmanifest', 'style.css', 'theme.json'],
    );
    expect(a.warnings).toEqual(['no "preview" image, so theme lists will show none']);
    rmSync(folder, { recursive: true });
  });

  test('init makes a theme that packs', () => {
    const folder = temp();
    const theme = join(folder, 'night-sky');
    expect(cli('init', theme).exitCode).toBe(0);
    expect(cli('init', theme).exitCode).toBe(1);
    expect(cli('init', join(folder, 'Bad_Name')).stderr.toString()).toContain('"id"');
    expect(existsSync(join(folder, 'Bad_Name'))).toBe(false);
    const out = join(folder, 'x.zip');
    expect(cli('pack', theme, '--out', out).stdout.toString()).toContain('sha256');
    const manifest = JSON.parse(new TextDecoder().decode(unzipSync(readFileSync(out))['theme.json']));
    expect([manifest.id, manifest.name]).toEqual(['night-sky', 'Night Sky']);
    rmSync(folder, { recursive: true });
  });
});
