# Changelog

What changed for people who use Dashb. The release workflow puts a version's section at the top of its release page.

## 0.3.0

Dashb can now find, install and update themes by itself, and comes with a second one.

**New**

- **Meridian theme:** smooth gauges and history charts, in dark or light, with large numbers on phones.
- **Get More:** browse and install themes from inside the app, and update them when you choose. You can also add other people's theme lists.
- **Metrics window:** see everything Dashb can measure on your PC, and why something is missing.
- **More devices at once:** up to 5 dashboards can be open instead of 3, and you can change the limit in **Settings**.
- **No more UAC prompt, if you prefer:** turn off **Read protected sensors** in **Settings**. You lose a few readings, such as CPU temperature.

**Better**

- A dashboard that can't connect now says why, instead of trying forever.
- A phone that goes to sleep or loses its connection no longer slows down the others.

**Before you update**

- Replace the old exe with the new one. Your settings are kept.
- Themes you installed yourself in 0.2.0 won't open until their author updates them.
- Meridian and Segmented LED are installed on the first start and can be removed.

**For theme makers:** there is now a [theme guide](https://github.com/4piu/dashb/blob/main/docs/themes.md) and an [SDK](https://www.npmjs.com/package/dashb-theme-sdk) with a fake PC to test against. Metric names have changed since 0.2.0.

## 0.2.0

**New**

- **Run on startup:** Dashb can start in the system tray when you sign in.

**Better**

- Your Basic Auth password is no longer stored, only a salted hash of it. Changing it signs out every device.
- Console windows no longer keep popping up after an NVIDIA driver update.
- A slow sensor no longer freezes the dashboard.
- Network speeds are correct when several dashboards are open.
- App icons have properly transparent corners.

**Before you update**

- Settings start fresh, because the old ones held your password in plain text. Dashb deletes them, so enter your port and login again.

## 0.1.1

- Fixed the sensor helper crashing when its connection to Dashb dropped.

## 0.1.0

The first release: a live dashboard of your PC for any browser on your network.

- CPU, GPU, memory, network and disk readings, including CPU temperature and power through an optional sensor helper.
- The Segmented LED theme, and installing other themes from a zip file.
- Works on old phones and tablets, and can be added to the home screen.
- Runs from the system tray, with optional password protection.
