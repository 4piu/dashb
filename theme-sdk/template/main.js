import { connect, openThemeSelector } from '/sdk/v1.js';

// Declare what you use here in theme.json too.
const TILES = [
  { metric: 'cpu.utilization', label: 'CPU', unit: '%' },
  { metric: 'memory.utilization', label: 'Memory', unit: '%' },
  { metric: 'gpu.utilization', label: 'GPU', unit: '%' },
  { metric: 'cpu.temperature', label: 'CPU temperature', unit: '°C' },
];

const outputs = new Map();
for (const { metric, label } of TILES) {
  const tile = document.createElement('section');
  const output = document.createElement('output');
  tile.append(label, output);
  document.getElementById('tiles').append(tile);
  outputs.set(metric, output);
}

function show(metric, value) {
  const { unit } = TILES.find((tile) => tile.metric === metric);
  // null: the reading failed. undefined: this PC doesn't have it, or there is no connection.
  outputs.get(metric).textContent = value == null ? '--' : Math.round(value) + unit;
}

const dashb = connect({ name: 'my-theme' });

dashb.onStatus(({ state, message }) => {
  document.getElementById('status').textContent = state === 'live' ? '' : (message ?? state);
  if (state !== 'live') {
    TILES.forEach(({ metric }) => show(metric));
  }
});

// Metrics can go while connected, such as when a driver is updated.
dashb.onMetrics(({ available }) => {
  const names = new Set(available.map(({ name }) => name));
  TILES.filter(({ metric }) => !names.has(metric)).forEach(({ metric }) => show(metric));
});

dashb.watch([...outputs.keys()], { intervalMs: 1000 }, ({ values }) => {
  // Holds only what just arrived.
  Object.entries(values).forEach(([metric, value]) => show(metric, value));
});

// Every theme needs a way back.
document.getElementById('change-theme').addEventListener('click', openThemeSelector);
