# Contributing to Dashb

## Setup

You need [uv](https://docs.astral.sh/uv/) (which provides Python 3.14),
[Bun](https://bun.sh/), and on Windows the
[.NET 8 SDK](https://dotnet.microsoft.com/) for the sensor helper.

```powershell
uv sync

cd web-app
bun install
bun run build
cd ..

# Windows only, optional: without it the elevated sensors are unavailable
dotnet publish helpers/lhm-helper/Dashb.LhmHelper.csproj -c Release -r win-x64 --self-contained true
```

## Run

```powershell
uv run python -m dashb            # GUI + tray, which starts the server
uv run python -m dashb --server   # server only, logs to the terminal
```

The server listens on `0.0.0.0:8080`. Without the GUI, configure it with
environment variables:

| Variable | Purpose |
| --- | --- |
| `DASHB_HOST`, `DASHB_PORT` | Bind address |
| `DASHB_MAX_CLIENTS` | Connected clients allowed, 1-100 (default 5) |
| `DASHB_USERNAME`, `DASHB_PASSWORD_HASH` | Basic Auth; the hash comes from `dashb.auth.hash_password` |
| `DASHB_WEBROOT_PATH` | Built web app (default `web-app/dist`) |
| `DASHB_USER_THEME_PATH` | User-installed themes |
| `DASHB_LHM_HELPER_PATH` | Sensor helper executable |
| `DASHB_SENSOR_HELPER` | `0` never starts the sensor helper, so there is no UAC prompt |

Things to know when running locally:

- If the sensor helper has been published, starting the server on Windows shows a
  UAC prompt, unless `DASHB_SENSOR_HELPER` is `0`.
- The server serves the *built* web app. After a web change, run `bun run build` and
  refresh the browser.
- For quicker work on the selector or `debug`, run `bun run dev` in `web-app/` and open
  `http://localhost:5173/` or `/theme/debug/`. It takes live data from a Dashb server on
  port 8080; set `DASHB_DEV_SERVER` (such as `http://localhost:3000`) for another address.
- The other stock themes are developed in
  [dashb-themes](https://github.com/4piu/dashb-themes). To ship a local build of them, see
  [web-app](../web-app/README.md). Dashb installs them into the user themes folder on its
  first run, which is when `installed-themes.json` next to that folder doesn't exist.
- To see a theme on other hardware, run the fake server in `theme-sdk/` with
  `bun bin/cli.js dev` and point `DASHB_DEV_SERVER` at `http://127.0.0.1:8090`.
- After a Python change, restart the server.
- Only one GUI instance can run, and it shares its settings (in the registry) with
  an installed copy.

## Test and lint

```powershell
uv run python -m unittest discover -s tests

cd web-app
bun run lint
bun run build   # also type-checks

cd ../theme-sdk
bun install     # first time only
bun run test    # type-checks, then runs against the fake server
```

The release workflow does not run tests or lint, so run them before you push.

A test that imports `dashb.server` must first disable the sensor helper, or the test
run can raise a UAC prompt. See the top of [tests/test_auth.py](../tests/test_auth.py).

## Layout

| Path | Contents |
| --- | --- |
| `dashb/entry.py` | Entry point: GUI, or server with `--server` |
| `dashb/ui.py` | Qt window, tray, settings; runs the server as a child process |
| `dashb/ui_themes.py`, `ui_registry.py`, `ui_metrics.py` | Themes and metrics windows, registry downloads |
| `dashb/registry.py`, `theme_records.py` | Reading registries, choosing updates, and where installed themes came from |
| `dashb/metric_report.py` | How the server tells the app what this PC can measure |
| `dashb/server.py` | Quart/Hypercorn HTTP and WebSocket server, auth |
| `dashb/scheduler.py` | One shared sampler per subscribed metric |
| `dashb/probe/` | Metric providers, one module per category |
| `dashb/theme.py`, `theme_install.py` | Theme discovery, serving, zip install |
| `helpers/lhm-helper/` | C# [sensor helper](../helpers/lhm-helper/README.md) |
| `web-app/` | [Theme selector, `debug` theme, stock theme versions](../web-app/README.md) |
| `theme-sdk/` | [Theme SDK v1](../theme-sdk/README.md) and fake server; served at `/sdk/v1.js` |
| `docs/protocol.md` | [WebSocket protocol](protocol.md) |
| `docs/themes.md` | [Guide for theme authors](themes.md) |
| `docs/metrics.md` | [Metric names and units](metrics.md) |

## How it fits together

The GUI starts the server as a separate process (the same exe or interpreter with
`--server`) and passes settings through `DASHB_*` environment variables. Browsers
load a theme over HTTP, then receive metrics over `/ws`.

Rules the code relies on:

- **Probes run on one worker thread.** This keeps slow reads off the event loop and
  means probe module state needs no locks. Collect through `MetricCatalog.collect`.
- **The metric catalog is built once, at server start.** A metric that is not
  readable then is not offered until restart.
- **UAC is requested at most once per server process.** Never add a retry that
  launches the elevated helper again.
- **Child processes must be windowless.** The packaged app has no console, so pass
  `CREATE_NO_WINDOW` on Windows.
- **Theme files and zips are untrusted.** Keep the path traversal and size checks.
- **Passwords are never stored**, only a salted scrypt hash.
- **Import statically.** PyInstaller cannot see modules loaded by string name.

## Adding a metric

1. Pick the module in `dashb/probe/` for its category.
2. Name it by the [naming rules](metrics.md#naming). Themes depend on names and
   units, so never rename or remove one.
3. Add it with its unit to the module's `METRICS`, and handle it in
   `get_supported_metrics`, `supports_metric`, `unavailable_reason` and
   `collect_metric`. Add it to the table in `docs/metrics.md` too; a test
   compares the two.
4. Only report it as supported when this machine can actually read it.
5. A new module must also be added to `PROBE_MODULES` in `dashb/probe/__init__.py`.
6. Add a test, and show the metric in a theme if it should be visible.

## Conventions

- Commit subjects are short and imperative, for example
  `Run probe reads off the event loop`.
- Dashb is pre-1.0 with no user base to protect. Prefer a clean design over
  migrations and compatibility shims.
- Windows is the only packaged platform, but keep the server and web code portable.
- Update the docs in the same change as the behaviour they describe.

## Build and release

After the setup steps:

```powershell
uv run pyinstaller dashb.spec --noconfirm   # -> dist/Dashb.exe
```

To release:

1. To give new installs newer stock themes, update
   [web-app/stock-themes.json](../web-app/README.md). Existing ones update from the registry.
2. Set the new version in both `pyproject.toml` and `dashb/__init__.py` (a test
   checks that they match), then run `uv lock`.
3. Describe the version in [CHANGELOG.md](../CHANGELOG.md), which becomes the top of the
   release page. Write for people who use Dashb: what they can now do, what got better, and
   what to know before updating. Leave out internal changes, and keep each bullet on one
   line, because release pages show every line break.
4. Push to `main`.
5. Run the **Build and release (Windows)** workflow
   ([release.yml](../.github/workflows/release.yml)) manually. It builds the exe and
   publishes a GitHub Release.

To release the theme SDK to npm:

1. Raise `version` in `theme-sdk/package.json` and push to `main`.
2. Run the **Release theme SDK (npm)** workflow
   ([release-sdk.yml](../.github/workflows/release-sdk.yml)) manually. It runs the SDK tests
   first. npm trusts that workflow directly, so no token is stored anywhere.
