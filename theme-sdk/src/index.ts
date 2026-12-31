// The Dashb theme SDK, API version 1. Once released, this interface
// can gain things but never lose or change them. Keep it in one file with no
// imports, so the compiled output can be loaded directly by plain HTML themes.

export const API_VERSION = 1;

export type Device = { id: string; name: string; [field: string]: unknown };

/** `null` means the metric exists but could not be read just now. */
export type MetricValue = number | string | null | (number | null)[] | Device[];

export type MetricValues = { [metric: string]: MetricValue | undefined };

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

export type WatchOptions = {
  /** How often to sample. Default 1000. The server allows 200 to 60000. */
  intervalMs?: number;
};

export type Stop = () => void;

export type Dashb = {
  /** Get values as they are sampled. Restored automatically after a reconnect. */
  watch(metrics: readonly string[], options: WatchOptions, callback: (sample: Sample) => void): Stop;
  watch(metrics: readonly string[], callback: (sample: Sample) => void): Stop;
  /**
   * Get values once, waiting for a connection if needed. Metrics this PC does
   * not have are null. Rejects only if the client is closed first.
   */
  read(metrics: readonly string[]): Promise<{ [metric: string]: MetricValue }>;
  /** Called with the current status at once, then on every change. */
  onStatus(callback: (status: Status) => void): Stop;
  /** Called once the PC's metrics are known, and again if they change. */
  onMetrics(callback: (metrics: Metrics) => void): Stop;
  /** End the connection for good. */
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

type Watch = { metrics: Set<string>; intervalMs: number; callback: (sample: Sample) => void };
type Read = {
  metrics: string[];
  resolve: (values: { [metric: string]: MetricValue }) => void;
  reject: (reason: Error) => void;
};

const DEFAULT_INTERVAL_MS = 1000;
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
  let lastTickAt = Date.now();
  let startedAt = 0;
  let nextId = 1;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let syncQueued = false;
  /** What the server is currently sending us: metric -> interval. */
  const subscribed = new Map<string, number>();

  const setStatus = (next: Status) => {
    if (next.state === status.state && next.code === status.code && next.message === status.message) {
      return;
    }
    status = next;
    for (const callback of [...statusCallbacks]) {
      notify(callback, status);
    }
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
      removed.forEach((metric) => subscribed.delete(metric));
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

  const handleMessage = (message: Message) => {
    switch (message.type) {
      case 'server_info':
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
        for (const callback of [...metricsCallbacks]) {
          notify(callback, metrics);
        }
        syncSubscriptions();
        return;
      case 'sample':
        for (const watch of [...watches]) {
          const values: MetricValues = {};
          let any = false;
          for (const { metric, value } of message.values ?? []) {
            if (watch.metrics.has(metric)) {
              values[metric] = value;
              any = true;
            }
          }
          // An earlier callback may have stopped this watch.
          if (any && watches.has(watch)) {
            notify(watch.callback, { time: message.ts_ms ?? 0, values });
          }
        }
        return;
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
      case 'error':
        console.warn(`[dashb] ${message.code}: ${message.message}`);
        return;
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
    startedAt = Date.now();
    // Once replaced, a socket's late events must not affect the new one.
    ws.addEventListener('open', () => {
      if (socket === ws) {
        lastMessageAt = Date.now();
        send({ type: 'hello', api_version: API_VERSION, client: { name: options.name } });
      }
    });
    ws.addEventListener('message', (event) => {
      if (socket !== ws) {
        return;
      }
      lastMessageAt = Date.now();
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
    const now = Date.now();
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
      const { intervalMs } = (third ? second : {}) as WatchOptions;
      const watch: Watch = {
        metrics: new Set(names),
        intervalMs: intervalMs && intervalMs > 0 ? intervalMs : DEFAULT_INTERVAL_MS,
        callback,
      };
      if (!closed) {
        watches.add(watch);
        queueSync();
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
      statusCallbacks.add(callback);
      notify(callback, status);
      return () => void statusCallbacks.delete(callback);
    },
    onMetrics(callback) {
      metricsCallbacks.add(callback);
      if (metrics) {
        notify(callback, metrics);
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
