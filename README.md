# Dashb

A real-time system dashboard for your PC, viewable from any browser on your LAN.

- **A PC monitor on any screen** - point an old phone or tablet at your PC and get a
  live CPU, GPU, RAM, network and disk dashboard. Up to 5 can be connected at once by default.
- **Nothing to install on the viewing device** - it only needs a browser on your LAN,
  and can add the dashboard to its home screen as a web app.
- **One portable exe** - runs from the Windows system tray, with optional start on
  sign-in.
- **Themeable** - ships with a segmented LED/LCD theme and a smooth chart theme, and
  installs custom themes from a `.zip`.
- **Deeper sensors when you want them** - a bundled LibreHardwareMonitor helper can
  elevate to read values such as CPU temperature and power.
- **Optional Basic Auth** - restrict who on your network can see it.

![Segmented LED theme showing live system readings](docs/screenshots/segments-theme.webp)

## Download and run

Grab the latest `Dashb-vX.Y.Z-win64.exe` from the [Releases](../../releases) page.
It's a single portable executable — no installer, nothing else to unpack.

1. Run the exe. Windows SmartScreen may warn that it's from an unrecognized
   publisher (the build isn't code-signed) — click **More info > Run anyway**.
2. Windows Firewall will likely prompt to allow network access the first time the
   server starts — allow it, or LAN devices won't be able to reach the dashboard.
3. When the server starts, a UAC prompt may appear to elevate the bundled
   LibreHardwareMonitor helper. This is only needed for certain sensors (e.g. some
   CPU temperature/power readings); declining it still gives you the rest. To never be
   asked, turn off **Read protected sensors** in **Settings**.
4. The app starts the server automatically and sits in the tray. Open
   `http://<this-pc's-LAN-IP>:8080` from another device on the same network to view
   the dashboard, or `http://localhost:8080` on the same machine.

Host, port, the number of connected clients, and Basic Auth can be changed from
**Settings** in the GUI window (reopen the window by clicking the tray icon). Each open
dashboard page counts as one client. Dashb offers to restart the server when a change
needs it.

The first run installs two themes, Meridian and Segmented LED. They update separately from
Dashb, and you can remove them; only the plain Debug theme is always there.

**Themes** lists, installs, updates and removes themes, and shows what a theme needs that
your PC doesn't have. **Get More** in that window offers themes from online lists called
registries. Dashb only goes online when you open that tab, check for updates, or turn on
**Check daily**. **Metrics** lists everything Dashb can measure and why some of it may be
unavailable.

The Basic Auth password is never stored: Dashb keeps only a salted scrypt hash, so
the Settings window can't show it back - leave the field empty to keep the current
password, or type a new one to replace it. Note that Basic Auth over plain HTTP
sends the password across your LAN essentially in cleartext, so use a password you
don't use anywhere else.

Enabling **Run on startup** registers the current executable for the current
Windows user and starts Dashb in the system tray after sign-in. If the optional
sensor-helper UAC prompt is declined or times out, Dashb will not prompt again in
the background; restart the server when you want to retry elevation.

## Uninstalling

Dashb is portable and doesn't register itself as an installed program, so there's
nothing to remove from "Apps & features." To fully clean up:

1. Quit the app from its tray icon (or **Quit** in the main window).
2. Delete the `Dashb.exe` file you downloaded.
3. Optional — remove leftover user data:
   - Installed themes and where they came from: `%APPDATA%\dashb`
   - Saved settings (host/port/client limit/sensor switch/auth username and password hash), stored in the
     registry rather than a file: `HKEY_CURRENT_USER\Software\4piu\Dashb` (remove
     via `regedit`, or `reg delete "HKCU\Software\4piu\Dashb" /f` in a terminal).
   - If **Run on startup** was enabled, its `Dashb` value under
     `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`.

## Other platforms

Only Windows builds are published right now. The server and web themes are
cross-platform, but macOS/Linux packaging hasn't been set up and validated yet —
run from source (below) on those platforms in the meantime.

## Building from source and contributing

See [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) for setup, running from source, tests and
building the exe. To make your own dashboard, see the
[theme guide](docs/themes.md).

## License

MIT — see [LICENSE](LICENSE).
