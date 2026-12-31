import {
  connect,
  type Metrics,
  type MetricValues,
  openThemeSelector,
  type Status,
} from 'dashb-theme-sdk';
import { useEffect, useState } from 'react';
import './style.css';

function formatValue(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((item) => formatValue(item)).join(', ')}]`;
  }
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(3);
  }
  if (value === null) {
    return 'n/a';
  }
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

function App() {
  const [status, setStatus] = useState<Status>({ state: 'connecting' });
  const [metrics, setMetrics] = useState<Metrics>({ available: [], unavailable: [] });
  const [values, setValues] = useState<MetricValues>({});
  const [lastUpdated, setLastUpdated] = useState<number | null>(null);

  useEffect(() => {
    const dashb = connect({ name: 'debug' });
    let stopWatching = () => {};

    dashb.onStatus((next) => {
      setStatus(next);
      if (next.state !== 'live') {
        setValues({});
      }
    });
    dashb.onMetrics((next) => {
      setMetrics(next);
      stopWatching();
      stopWatching = dashb.watch(
        next.available.map(({ name }) => name),
        ({ time, values: latest }) => {
          setValues((current) => ({ ...current, ...latest }));
          setLastUpdated(time);
        },
      );
    });

    return () => dashb.close();
  }, []);

  return (
    <main className="debug-screen">
      <header className="debug-header">
        <h1>dashb debug monitor</h1>
        <p>
          connection: {status.state}
          {status.message ? ` - ${status.message}` : ''}
        </p>
        <p>refresh: every 1s</p>
        <p>
          metrics: {metrics.available.length} available, {metrics.unavailable.length} unavailable
        </p>
        <p>last sample: {lastUpdated ? new Date(lastUpdated).toLocaleTimeString() : 'waiting...'}</p>
        <button className="debug-button" type="button" onClick={openThemeSelector}>
          change theme
        </button>
      </header>

      <section className="metric-list" aria-label="available metrics">
        {metrics.available.map(({ name, unit }) => {
          const value = values[name];
          return (
            <article key={name} className="metric-row">
              <div className="metric-name">{name}</div>
              <div className="metric-value">
                {value === undefined ? 'waiting...' : `${formatValue(value)} ${unit}`}
              </div>
            </article>
          );
        })}
      </section>

      <section className="metric-list metric-list-unavailable" aria-label="unavailable metrics">
        {metrics.unavailable.map(({ name, reason }) => (
          <article key={name} className="metric-row">
            <div className="metric-name">{name}</div>
            <div className="metric-value">unavailable: {reason}</div>
          </article>
        ))}
      </section>
    </main>
  );
}

export default App;
