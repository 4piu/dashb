# Making a theme

> **Preview.** Until Dashb declares its theme platform stable, anything here may change.

A theme is a folder of static web files with a `theme.json`. The server serves it at
`/theme/<id>/` and lists it in the theme selector.

## theme.json

```json
{
  "apiVersion": 1,
  "id": "my-theme",
  "name": "My Theme",
  "version": "1.0.0",
  "description": "Shown in the selector",
  "author": "you",
  "homepage": "https://example.com",
  "preview": "preview.webp",
  "metrics": {
    "required": ["cpu.utilization"],
    "optional": ["cpu.temperature", "gpu.*"]
  }
}
```

| Field | Required | Notes |
| --- | --- | --- |
| `apiVersion` | yes | `1`. Dashb won't open a theme made for a version it does not support. |
| `id` | yes | 1-64 of `a-z`, `0-9`, `-`, starting with a letter or digit. Not a name Windows reserves, such as `con`. Never change it: bookmarks and home screen apps contain it. |
| `name` | yes | |
| `version` | yes | [Semantic version](https://semver.org) |
| `metrics` | yes | [Metrics](metrics.md) the theme is useless without, and ones it can do without. `*` at the end matches the rest of a name. Undeclared metrics still work. |
| `entry` | no | HTML file next to `theme.json`. Default `index.html`. |
| `description`, `author`, `homepage` | no | |
| `preview` | no | Image file in the theme, ideally 640x360 |

## Writing a theme

Themes get their data through the [theme SDK](../theme-sdk/README.md). Its README has a
complete example in plain HTML, and a fake Dashb server for trying a theme against
different PCs and connection problems. The quickest start:

```sh
npx dashb-theme-sdk init my-theme   # plain HTML, no build step
npx dashb-theme-sdk dev my-theme    # try it with made-up metrics
npx dashb-theme-sdk pack my-theme   # check it and make my-theme.zip
```

- Refer to your own files with relative URLs, and include every icon and font you use.
  From Dashb itself, rely only on `/`, `/ws` and `/sdk/v1.js`.
- For home screen install, include a web app manifest with `"start_url": "./"` and
  `"scope": "/"`, so the theme selector opens inside the installed app.
- All themes share one browser storage. Start your keys with the theme's id.
- Support Safari 15 if you can. Old phones and tablets are often limited to it.

To install a theme, use **Themes > Install From Zip** in the app, or copy its folder into
`%APPDATA%\dashb\themes`. Installing replaces a theme with the same `id`, except `debug`,
which is built into Dashb. A zip has the files at its root or inside one folder, with at
most 50 MB uncompressed and 2000 entries.
If a theme can't be opened, the app and the theme selector say why.

## Publishing

You can share the zip as it is. To give people updates too, put a registry online: one JSON
file listing any number of themes, which they add under **Themes > Get More > Registries**.

```json
{
  "formatVersion": 1,
  "name": "My themes",
  "themes": [
    {
      "id": "my-theme",
      "name": "My Theme",
      "description": "Shown before installing",
      "author": "you",
      "preview": "preview.webp",
      "versions": [
        {
          "version": "1.0.0",
          "apiVersion": 1,
          "url": "https://github.com/you/my-theme/releases/download/v1.0.0/my-theme.zip",
          "sha256": "..."
        }
      ]
    }
  ]
}
```

- `dashb-theme-sdk pack` prints the `versions` entry; add the address of the zip.
  It leaves out hidden files, and zips next to `theme.json`.
- `url` and `preview` may be relative to the registry's address. Everything must be
  `https`.
- Dashb offers the newest version whose `apiVersion` it supports, so keep old ones listed.
  A pre-release such as `1.0.0-beta.1` is only offered when there is no normal version.
- Never change a published version, or its checksum stops matching. Fixes get a new number.
- Keep the registry's address the same. People's installed themes get updates only from it.

[dashb-themes](https://github.com/4piu/dashb-themes) does all this with a GitHub workflow.
