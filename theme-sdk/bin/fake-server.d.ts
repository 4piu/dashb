export type Scenario =
  | 'desktop'
  | 'many-cores'
  | 'no-gpu'
  | 'no-helper'
  | 'minimal'
  | 'full-load'
  | 'flaky';
export type Connection = 'online' | 'silent' | 'offline' | 'full';

export const SCENARIOS: Record<Scenario, { about: string }>;
export const CONNECTIONS: Record<Connection, string>;

/** The names of all metrics, without the ones for single devices. */
export function knownMetrics(): string[];

/**
 * Start a fake Dashb server. With `themeDir`, also serves that folder at
 * /theme/<id>/, using the id in its theme.json. Throws if that file breaks the rules.
 */
export function startFakeServer(options?: {
  host?: string;
  port?: number;
  scenario?: Scenario;
  connection?: Connection;
  themeDir?: string;
  log?: (message: string) => void;
}): Promise<{
  origin: string;
  wsUrl: string;
  themeUrl: string | null;
  /** Change the simulated PC or connection while clients are connected. */
  set(next: { scenario?: Scenario; connection?: Connection }): void;
  /** Metrics each connected client is subscribed to. */
  subscriptions(): string[][];
  close(): Promise<void>;
}>;
