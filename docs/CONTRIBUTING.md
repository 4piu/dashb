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
| `DASHB_USERNAME`, `DASHB_PASSWORD_HASH` | Basic Auth; the hash comes from `dashb.auth.hash_password` |
| `DASHB_WEBROOT_PATH` | Built web app (default `web-app/dist`) |
| `DASHB_USER_THEME_PATH` | User-installed themes |
| `DASHB_LHM_HELPER_PATH` | Sensor helper executable |

Things to know when running locally:

- If the sensor helper has been published, starting the server on Windows shows a
  UAC prompt.
- The server serves the *built* web app. After a web change, run `bun run build` and
  refresh the browser. `bun run dev` renders the UI but has no proxy to the server,
  so it shows no live data.
- After a Python change, restart the server.
- Only one GUI instance can run, and it shares its settings (in the registry) with
  an installed copy.

## Test and lint

```powershell
uv run python -m unittest discover -s tests

cd web-app
bun run lint
bun run build   # also type-checks
```

The release workflow does not run tests or lint, so run them before you push.

A test that imports `dashb.server` must first disable the sensor helper, or the test
run can raise a UAC prompt. See the top of [tests/test_auth.py](../tests/test_auth.py).

## Layout

| Path | Contents |
| --- | --- |
| `dashb/entry.py` | Entry point: GUI, or server with `--server` |
| `dashb/ui.py` | Qt window, tray, settings; runs the server as a child process |
| `dashb/server.py` | Quart/Hypercorn HTTP and WebSocket server, auth |
| `dashb/scheduler.py` | One shared sampler per subscribed metric |
| `dashb/probe/` | Metric providers, one module per category |
| `dashb/theme.py`, `theme_install.py` | Theme discovery, serving, zip install |
| `helpers/lhm-helper/` | C# [sensor helper](../helpers/lhm-helper/README.md) |
| `web-app/` | Theme selector, built-in themes, [theme SDK](../web-app/README.md) |
| `docs/protocol.md` | [WebSocket protocol](protocol.md) |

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
2. Declare it with `unit`, `kind` and `subscribable`, and handle it in
   `get_supported_metrics`, `supports_metric` and `collect_metric`.
3. Only report it as supported when this machine can actually read it.
4. A new module must also be added to `PROBE_MODULES` in `dashb/probe/__init__.py`.
5. Add a test, and show the metric in a theme if it should be visible.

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

1. Set the new version in both `pyproject.toml` and `dashb/__init__.py` (a test
   checks that they match), then run `uv lock`.
2. Push to `main`.
3. Run the **Build and release (Windows)** workflow
   ([release.yml](../.github/workflows/release.yml)) manually. It builds the exe and
   publishes a GitHub Release.
