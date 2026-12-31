# dashb-theme-sdk

Live PC metrics for [Dashb](https://github.com/4piu/dashb) themes, and a fake Dashb
server to develop them against.

> **Preview.** The interface may still change until Dashb declares its theme platform
> stable.

## Start a theme

```sh
npx dashb-theme-sdk init my-theme   # plain HTML, no build step
npx dashb-theme-sdk dev my-theme    # try it with made-up metrics
npx dashb-theme-sdk pack my-theme   # check it and make my-theme.zip
```

Install the zip in Dashb with **Themes > Install From Zip**. The
[theme guide](https://github.com/4piu/dashb/blob/main/docs/themes.md) covers `theme.json`
and publishing.

## Use it

With a build step:

```sh
npm install dashb-theme-sdk
```

```js
import { connect, openThemeSelector } from 'dashb-theme-sdk';
```

In plain HTML, Dashb serves the same module:

```html
<p id="status"></p>
<p>CPU <span id="cpu">--</span>%</p>
<button id="themes">Change theme</button>

<script type="module">
  import { connect, openThemeSelector } from '/sdk/v1.js';

  const $ = (id) => document.getElementById(id);
  const dashb = connect({ name: 'my-theme' });

  dashb.onStatus(({ state, message }) => {
    $('status').textContent = state === 'live' ? '' : (message ?? state);
  });
  dashb.watch(['cpu.utilization'], { intervalMs: 500 }, ({ values }) => {
    const cpu = values['cpu.utilization'];
    $('cpu').textContent = cpu == null ? '--' : Math.round(cpu);
  });
  $('themes').onclick = openThemeSelector;
</script>
```

## Functions

| | |
| --- | --- |
| `watch(metrics, { intervalMs }, callback)` | Calls back with `{ time, values }`: the current values first, then new ones, at most one per `intervalMs` for each metric. Returns a function that stops it. Works before the connection is ready, and is restored after a reconnect. |
| `read(metrics)` | Promise of the values, once. Rejects if the request is refused or the connection is closed with `close()`. |
| `onStatus(callback)` | `{ state, code, message }`, at once and on every change. |
| `onMetrics(callback)` | `{ available, unavailable }` for this PC, with the reason for each missing metric. Once they are known, then whenever they change. |
| `close()` | Ends the connection. No callback is called after it. |
| `openThemeSelector()` | Opens the page where the user picks a theme. Every theme needs a way to reach it. |

Good to know:

- `values` holds what just arrived, not everything you watch. Merge it into your state.
- `null` means a reading failed. A metric this PC does not have never arrives, and
  `read` gives `null` for it.
- The PC's metrics can change while connected. Use `onMetrics` to drop the ones that are gone.
- In any state other than `live`, including ones added later, don't present old numbers as current.
- When `state` is `refused`, show `message`. The SDK keeps retrying by itself.

Metric names and units are in the
[metric list](https://github.com/4piu/dashb/blob/main/docs/metrics.md).

## Develop without Dashb

```sh
npx dashb-theme-sdk dev path/to/theme
```

This serves the theme folder with made-up metrics. Its control page, printed at start,
switches the simulated PC and connection while the theme is open:

- **PC:** `desktop`, `many-cores`, `no-gpu`, `no-helper`, `minimal`, `full-load`, `flaky`
- **Connection:** `online`, `silent`, `offline`, `full`

It prints a warning when the theme uses a metric that `theme.json` does not declare. Add
`--lan` to open the theme on a phone; it prints the addresses to try.

If your theme has its own dev server, run `npx dashb-theme-sdk dev` beside it and proxy `/ws` to it. In
Vite:

```js
server: { proxy: { '/ws': { target: 'http://127.0.0.1:8090', ws: true } } }
```

For automated tests, start it from code:

```js
import { startFakeServer } from 'dashb-theme-sdk/fake-server';

const server = await startFakeServer({ scenario: 'no-gpu', themeDir: 'dist' });
// open server.themeUrl, then:
server.set({ connection: 'offline' });
await server.close();
```
