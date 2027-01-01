# Web app

The theme selector, the `debug` theme, and the build that adds the stock themes. To make
a theme, see the [theme guide](../docs/themes.md).

| Path | Contents |
| --- | --- |
| `src/theme-selector/` | The page at `/` |
| `theme/debug/` | The `debug` theme. `public/` holds its `theme.json`, preview and icons. |
| `stock-themes.json` | Versions of the [stock themes](https://github.com/4piu/dashb-themes) to ship |

`bun run build` builds the selector and `debug`, compiles the [theme SDK](../theme-sdk/README.md)
to `/sdk/v1.js`, and downloads the stock themes' zips into `dist/starter-themes/`. Dashb
installs those on its first run only. `debug` is the one theme that is part of the app.

To update a stock theme, copy its version, address and checksum from
[registry.json](https://github.com/4piu/dashb-themes/blob/main/registry.json). To ship
themes you built yourself, run `bun run pack` in `dashb-themes` and set `DASHB_THEMES_DIR`
to its `out` folder.

The build targets Safari 15 so that old phones and tablets keep working. Check new CSS and
browser APIs against it.

See [CONTRIBUTING.md](../docs/CONTRIBUTING.md) for build and run commands.
