// The Dashb theme SDK, API version 1. Once released, this interface
// can gain things but never lose or change them. Keep it in one file with no
// imports, so the compiled output can be loaded directly by plain HTML themes.

export const API_VERSION = 1;

export type Device = { id: string; name: string; [field: string]: unknown };

/**
 * `null` means the metric exists but could not be read just now. New metrics may bring
 * other kinds of value, so ignore what you don't recognise.
 */
export type MetricValue = number | string | null | (number | null)[] | Device[];

/**
 * The metrics in docs/metrics.md. Others, such as `gpu[0].power` or ones newer than this
 * SDK, work too but can be any MetricValue.
 */
export interface MetricValues {
  'cpu.utilization'?: number | null;
  'cpu.utilization.per_core'?: (number | null)[] | null;
  'cpu.temperature'?: number | null;
  'cpu.power'?: number | null;
  'cpu.power.per_core'?: (number | null)[] | null;
  'cpu.voltage'?: number | null;
  'cpu.voltage.per_core'?: (number | null)[] | null;
  'cpu.clock'?: number | null;
  'cpu.clock.per_core'?: (number | null)[] | null;
  'cpu.clock_effective'?: number | null;
  'cpu.clock_effective.per_core'?: (number | null)[] | null;
  'cpu.cores.logical'?: number | null;
  'cpu.cores.physical'?: number | null;
  'gpu.utilization'?: number | null;
  'gpu.temperature'?: number | null;
  'gpu.power'?: number | null;
  'gpu.power.limit'?: number | null;
  'gpu.clock'?: number | null;
  'gpu.fan_speed'?: number | null;
  'gpu.memory.used'?: number | null;
  'gpu.memory.total'?: number | null;
  'gpu.memory.clock'?: number | null;
  'gpu.devices'?: Device[] | null;
  'memory.used'?: number | null;
  'memory.available'?: number | null;
  'memory.total'?: number | null;
  'memory.utilization'?: number | null;
  'swap.used'?: number | null;
  'swap.total'?: number | null;
  'swap.utilization'?: number | null;
  'disk.read_rate'?: number | null;
  'disk.write_rate'?: number | null;
  'disk.devices'?: Device[] | null;
  'network.receive_rate'?: number | null;
  'network.send_rate'?: number | null;
  'network.devices'?: Device[] | null;
  'host.name'?: string | null;
  'host.os'?: string | null;
  'host.uptime'?: number | null;
  [metric: string]: MetricValue | undefined;
}

export type Sample = {
  /** Server clock in milliseconds. Only compare it with other samples. */
  time: number;
  /** The metrics that just arrived, which may not be all the watched ones. */
  values: MetricValues;
};

export type Metrics = {
  available: { name: string; unit: string }[];
  /** Reasons include no_device, needs_helper, unsupported_os and not_reported. */
  unavailable: { name: string; reason: string }[];
};

export type Status = {
  /**
   * - connecting: first attempt in progress
   * - live: connected
   * - stale: the server went quiet, so values can't be trusted
   * - offline: connection lost, retrying
   * - refused: the server said no; see code and message. Still retrying.
   *
   * More may be added. Treat any state but live as not live.
   */
  state: 'connecting' | 'live' | 'stale' | 'offline' | 'refused';
  /** Set when refused, e.g. too_many_clients, unauthorized or unsupported_api. */
  code?: string;
  message?: string;
};

export type ConnectOptions = {
  /** Identifies the theme in the server's logs. */
  name: string;
  /** WebSocket address. Defaults to the server that served the page. */
  url?: string;
};

/** What `read` gives: a value or null for every name asked for. */
export type ReadValues<M extends string> = { [K in M]: Exclude<MetricValues[K], undefined> };

export type WatchOptions = {
  /**
   * The least time between two values of the same metric. Default 1000. The server allows
   * 200 to 60000.
   */
  intervalMs?: number;
};

export type Stop = () => void;

export type Dashb = {
  /**
   * Get values as they are sampled, starting with the current ones. Restored
   * automatically after a reconnect.
   */
  watch(metrics: readonly string[], options: WatchOptions | undefined, callback: (sample: Sample) => void): Stop;
  watch(metrics: readonly string[], callback: (sample: Sample) => void): Stop;
  /**
   * Get values once, waiting for a connection if needed. Metrics this PC does
   * not have are null. Rejects if the server refuses the request or the client is closed.
   */
  read<M extends string>(metrics: readonly M[]): Promise<ReadValues<M>>;
  /** Called with the current status at once, then on every change. */
  onStatus(callback: (status: Status) => void): Stop;
  /** Called once the PC's metrics are known, then whenever they change. */
  onMetrics(callback: (metrics: Metrics) => void): Stop;
  /** End the connection for good. No callback is called after this. */
  close(): void;
};

type Message = {
  type: string;
  id?: string;
  ts_ms?: number;
  code?: string;
  message?: string;
  values?: { metric: string; value: MetricValue }[];
  metrics?: { metric: string; unit?: string }[];
  unavailable?: { metric: string; reason: string }[];
};

type Watch = {
  metrics: Set<string>;
  intervalMs: number;
  callback: (sample: Sample) => void;
  /** When each metric may be delivered next, by the server's clock. */
  due: Map<string, number>;
};
type Read = {
  metrics: string[];
  // The caller's type depends on the names it asked for.
  resolve: (values: any) => void;
  reject: (reason: Error) => void;
};

const DEFAULT_INTERVAL_MS = 1000;
const MAX_INTERVAL_MS = 60000;
const CONNECT_TIMEOUT_MS = 5000;
const RETRY_MS = 1200;
const RETRY_REFUSED_MS = 3000;
const TICK_MS = 1000;
const STALE_MS = 3500;
// The server accepts 128 per message.
const SUBSCRIBE_BATCH = 100;

/** Open the page where the user picks a theme. Every theme must offer this. */
export function openThemeSelector(): void {
  window.location.assign('/');
}

function defaultUrl(): string {
  const { protocol, host } = window.location;
  return `${protocol === 'https:' ? 'wss:' : 'ws:'}//${host}/ws`;
}

/** Call theme code without letting its exceptions break the connection. */
function notify<T>(callback: (value: T) => void, value: T): void {
  try {
    callback(value);
  } catch (error) {
    console.error('[dashb] a theme callback failed', error);
  }
}

/**
 * Whether a watch should get a value sampled at `time`. The server samples at the shortest
 * interval any client asked for, so values can come more often than this watch wants.
 */
function takeIfDue({ due, intervalMs }: Watch, metric: string, time: number): boolean {
  const next = due.get(metric);
  // How early it is. Far too early means the server's clock was set back.
  const early = next === undefined ? 0 : next - time;
  if (early > intervalMs * 0.1 && early < intervalMs * 2) {
    return false;
  }
  // Counting from when it was due keeps the average right, unless it fell behind.
  const onTime = next !== undefined && Math.abs(early) < intervalMs;
  due.set(metric, (onTime ? next : time) + intervalMs);
  return true;
}

export function connect(options: ConnectOptions): Dashb {
  const url = options.url ?? defaultUrl();

  const watches = new Set<Watch>();
  const reads = new Map<string, Read>();
  const statusCallbacks = new Set<(status: Status) => void>();
  const metricsCallbacks = new Set<(metrics: Metrics) => void>();

  let status: Status = { state: 'connecting' };
  let metrics: Metrics | null = null;
  let closed = false;
  let socket: WebSocket | null = null;
  let ready = false;
  let refused = false;
  let lastMessageAt = 0;
  let lastTickAt = performance.now();
  let startedAt = 0;
  let nextId = 1;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let syncQueued = false;
  /** What the server is currently sending us: metric -> interval. */
  const subscribed = new Map<string, number>();
  /** The last value of each subscribed metric, for watches that start later. */
  const latest = new Map<string, { time: number; value: MetricValue }>();

  const notifyAll = <T>(callbacks: Set<(value: T) => void>, value: T) => {
    for (const callback of [...callbacks]) {
      // An earlier callback may have removed this one.
      if (callbacks.has(callback)) {
        notify(callback, value);
      }
    }
  };

  const setStatus = (next: Status) => {
    if (next.state === status.state && next.code === status.code && next.message === status.message) {
      return;
    }
    status = next;
    notifyAll(statusCallbacks, status);
  };

  const send = (message: object) => {
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify(message));
    }
  };

  const syncSubscriptions = () => {
    syncQueued = false;
    if (!ready || !metrics) {
      return;
    }
    const available = new Set(metrics.available.map(({ name }) => name));
    const wanted = new Map<string, number>();
    for (const watch of watches) {
      for (const metric of watch.metrics) {
        if (available.has(metric)) {
          wanted.set(metric, Math.min(wanted.get(metric) ?? Infinity, watch.intervalMs));
        }
      }
    }

    const removed = [...subscribed.keys()].filter((metric) => !wanted.has(metric));
    if (removed.length > 0) {
      send({ type: 'unsubscribe', metrics: removed });
      for (const metric of removed) {
        subscribed.delete(metric);
        latest.delete(metric);
        watches.forEach((watch) => watch.due.delete(metric));
      }
    }
    const changed = [...wanted].filter(([metric, interval]) => subscribed.get(metric) !== interval);
    for (let i = 0; i < changed.length; i += SUBSCRIBE_BATCH) {
      send({
        type: 'subscribe',
        subscriptions: changed
          .slice(i, i + SUBSCRIBE_BATCH)
          .map(([metric, interval_ms]) => ({ metric, interval_ms })),
      });
    }
    changed.forEach(([metric, interval]) => subscribed.set(metric, interval));
  };

  // Themes often start several watches in a row; send them as one request.
  const queueSync = () => {
    if (!syncQueued) {
      syncQueued = true;
      queueMicrotask(syncSubscriptions);
    }
  };

  const sendRead = (id: string, read: Read) => {
    send({ type: 'query', id, metrics: read.metrics });
  };

  const deliver = (watch: Watch, time: number, values: { metric: string; value: MetricValue }[]) => {
    const due = values.filter(
      ({ metric }) => watch.metrics.has(metric) && takeIfDue(watch, metric, time),
    );
    // An earlier callback may have stopped this watch.
    if (due.length > 0 && watches.has(watch)) {
      notify(watch.callback, {
        time,
        values: Object.fromEntries(due.map(({ metric, value }) => [metric, value])) as MetricValues,
      });
    }
  };

  /** Without this, a watch on a metric already sampled every minute could wait a minute. */
  const deliverLatest = (watch: Watch) => {
    [...watch.metrics]
      .flatMap((metric) => {
        const last = latest.get(metric);
        return last ? [{ metric, ...last }] : [];
      })
      .sort((a, b) => a.time - b.time)
      .forEach((last) => deliver(watch, last.time, [last]));
  };

  const handleMessage = (message: Message) => {
    switch (message.type) {
      case 'server_info': {
        const previous = JSON.stringify(metrics);
        metrics = {
          available: (message.metrics ?? []).map(({ metric, unit }) => ({
            name: metric,
            unit: unit ?? '',
          })),
          unavailable: (message.unavailable ?? []).map(({ metric, reason }) => ({
            name: metric,
            reason,
          })),
        };
        if (!ready) {
          ready = true;
          reads.forEach((read, id) => sendRead(id, read));
        }
        setStatus({ state: 'live' });
        if (JSON.stringify(metrics) !== previous) {
          notifyAll(metricsCallbacks, metrics);
        }
        syncSubscriptions();
        return;
      }
      case 'sample': {
        const time = message.ts_ms ?? Date.now();
        // Some may still arrive after they were unsubscribed from, or have gone.
        const values = (message.values ?? []).filter(({ metric }) => subscribed.has(metric));
        values.forEach(({ metric, value }) => latest.set(metric, { time, value }));
        for (const watch of [...watches]) {
          deliver(watch, time, values);
        }
        return;
      }
      case 'query_result': {
        const read = reads.get(message.id ?? '');
        if (read) {
          reads.delete(message.id ?? '');
          const values: { [metric: string]: MetricValue } = {};
          read.metrics.forEach((metric) => (values[metric] = null));
          message.values?.forEach(({ metric, value }) => (values[metric] = value));
          read.resolve(values);
        }
        return;
      }
      case 'refused':
        refused = true;
        setStatus({ state: 'refused', code: message.code, message: message.message });
        return;
      case 'error': {
        const read = reads.get(message.id ?? '');
        if (read) {
          reads.delete(message.id ?? '');
          read.reject(new Error(`Dashb refused the request: ${message.message}`));
        } else {
          console.warn(`[dashb] ${message.code}: ${message.message}`);
        }
        return;
      }
      default:
        // Replies we don't need, and message types newer than this SDK.
        return;
    }
  };

  /** Give up on the current socket, if any, and schedule another attempt. */
  const retry = () => {
    const old = socket;
    socket = null;
    ready = false;
    subscribed.clear();
    latest.clear();
    watches.forEach((watch) => watch.due.clear());
    old?.close();
    clearTimeout(retryTimer);
    if (!closed) {
      retryTimer = setTimeout(open, refused ? RETRY_REFUSED_MS : RETRY_MS);
    }
  };

  const open = () => {
    const ws = new WebSocket(url);
    socket = ws;
    refused = false;
    startedAt = performance.now();
    // Once replaced, a socket's late events must not affect the new one.
    ws.addEventListener('open', () => {
      if (socket === ws) {
        lastMessageAt = performance.now();
        send({ type: 'hello', api_version: API_VERSION, client: { name: options.name } });
      }
    });
    ws.addEventListener('message', (event) => {
      if (socket !== ws) {
        return;
      }
      lastMessageAt = performance.now();
      let message: unknown;
      try {
        message = JSON.parse(String(event.data));
      } catch {
        return;
      }
      if (message && typeof message === 'object') {
        handleMessage(message as Message);
      }
    });
    ws.addEventListener('close', () => {
      if (socket === ws) {
        if (!refused) {
          setStatus({ state: 'offline' });
        }
        retry();
      }
    });
  };

  // A PC that goes to sleep never closes its connections, and the browser can take
  // minutes to notice. So check that the server still answers.
  const tick = () => {
    const now = performance.now();
    const wasSuspended = now - lastTickAt > TICK_MS * 2.5;
    lastTickAt = now;
    if (!socket) {
      return;
    }
    if (socket.readyState === WebSocket.CONNECTING) {
      if (now - startedAt > CONNECT_TIMEOUT_MS) {
        setStatus({ state: 'offline' });
        retry();
      }
      return;
    }
    if (wasSuspended) {
      // This page was in the background. Its silence says nothing about the server.
      lastMessageAt = now - TICK_MS;
    }
    const silence = now - lastMessageAt;
    if (silence > STALE_MS) {
      setStatus({ state: 'stale' });
      retry();
    } else if (ready && silence >= TICK_MS * 0.9) {
      send({ type: 'ping' });
    }
  };

  open();
  const tickTimer = setInterval(tick, TICK_MS);

  return {
    watch(names: readonly string[], second: unknown, third?: unknown): Stop {
      const callback = (third ?? second) as Watch['callback'];
      const intervalMs = third ? (second as WatchOptions | undefined)?.intervalMs : undefined;
      const watch: Watch = {
        metrics: new Set(names),
        intervalMs:
          intervalMs && intervalMs > 0 ? Math.min(intervalMs, MAX_INTERVAL_MS) : DEFAULT_INTERVAL_MS,
        callback,
        due: new Map(),
      };
      if (!closed) {
        watches.add(watch);
        queueSync();
        queueMicrotask(() => deliverLatest(watch));
      }
      return () => {
        if (watches.delete(watch)) {
          queueSync();
        }
      };
    },
    read(names) {
      return new Promise((resolve, reject) => {
        if (closed) {
          reject(new Error('The Dashb connection is closed'));
          return;
        }
        const id = `read-${nextId++}`;
        const read = { metrics: [...names], resolve, reject };
        reads.set(id, read);
        if (ready) {
          sendRead(id, read);
        }
      });
    },
    onStatus(callback) {
      if (!closed) {
        statusCallbacks.add(callback);
        notify(callback, status);
      }
      return () => void statusCallbacks.delete(callback);
    },
    onMetrics(callback) {
      if (!closed) {
        metricsCallbacks.add(callback);
        if (metrics) {
          notify(callback, metrics);
        }
      }
      return () => void metricsCallbacks.delete(callback);
    },
    close() {
      if (closed) {
        return;
      }
      closed = true;
      clearInterval(tickTimer);
      watches.clear();
      statusCallbacks.clear();
      metricsCallbacks.clear();
      retry();
      reads.forEach((read) => read.reject(new Error('The Dashb connection is closed')));
      reads.clear();
    },
  };
}
