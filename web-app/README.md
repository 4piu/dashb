# Dashb themes

A theme is a folder of static web files with a `theme.json`. The server serves it at
`/theme/<id>/` and lists it in the theme selector.

## theme.json

```json
{
  "id": "my-theme",
  "name": "My Theme",
  "version": "0.1.0",
  "entry": "index.html",
  "description": "Shown in the selector",
  "author": "",
  "minServerVersion": "0.1.0"
}
```

`id` may use lowercase letters, numbers, `-` and `_`. `entry` defaults to
`index.html`. An older server shows a warning if it is below `minServerVersion`.

## A theme with no build step

```html
<pre id="out">connecting...</pre>
<script src="/theme-runtime.js"></script>
<script>
  const client = DashbRuntime.connectDashb({
    onServerInfo: () =>
      client.subscribe([{ metric: 'cpu.utilization', interval_ms: 1000 }]),
    onSample: (message) => {
      document.getElementById('out').textContent = message.values[0].value;
    },
  });
</script>
```

Save it as `index.html` next to `theme.json`. Zip them (at the root, or inside one
folder) and use **Install theme** in the app, or copy the folder into
`%APPDATA%\dashb\themes`. A user theme replaces a built-in one with the same `id`.
A zip is limited to 50 MB uncompressed and 2000 entries.

SDK behaviour to plan for:

- Subscribe inside `onServerInfo`. It runs after every reconnect, and subscriptions
  are not restored for you.
- The client reconnects if nothing arrives for 3 seconds. If all your intervals are
  longer, raise `staleTimeoutMs`.

Metric names and messages are in the [protocol reference](../docs/protocol.md).

## Adding a built-in theme

1. Add `theme/<id>/index.html` and `theme/<id>/theme.json`.
2. Put the source in `src/themes/<id>/`, importing from `../../theme-sdk`.
3. Add the HTML file to `build.rollupOptions.input` in `vite.config.ts`.
4. For home screen install, add `public/manifest-<id>.webmanifest` and link it from
   the HTML.

The build targets Safari 15 so that old phones and tablets keep working. Check new
CSS and browser APIs against it.

See [CONTRIBUTING.md](../docs/CONTRIBUTING.md) for build and run commands.
