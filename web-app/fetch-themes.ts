// Puts the zips of the stock themes listed in stock-themes.json into dist/starter-themes/, for
// Dashb to install on its first run. They come from https://github.com/4piu/dashb-themes, and
// downloads are kept for the next build.
//
// To bundle themes built locally instead, run `bun run pack` in dashb-themes and set
// DASHB_THEMES_DIR to its `out` folder.
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

type StockTheme = { id: string; version: string; url: string; sha256: string }

const webApp = fileURLToPath(new URL('.', import.meta.url))
const output = resolve(webApp, 'dist/starter-themes')
const cache = resolve(webApp, 'node_modules/.cache/dashb-themes')
const localDir = process.env.DASHB_THEMES_DIR
const themes: StockTheme[] = JSON.parse(readFileSync(resolve(webApp, 'stock-themes.json'), 'utf8'))

async function load({ id, version, url, sha256 }: StockTheme): Promise<Uint8Array> {
  if (localDir) {
    return readFileSync(resolve(localDir, `${id}.zip`))
  }
  const cached = resolve(cache, `${sha256}.zip`)
  if (existsSync(cached)) {
    return readFileSync(cached)
  }
  const response = await fetch(url)
  if (!response.ok) {
    throw new Error(`Could not download ${id} ${version}: HTTP ${response.status} from ${url}`)
  }
  const zip = new Uint8Array(await response.arrayBuffer())
  const actual = createHash('sha256').update(zip).digest('hex')
  if (actual !== sha256) {
    throw new Error(`${id} ${version} has the wrong checksum: ${actual}`)
  }
  mkdirSync(cache, { recursive: true })
  writeFileSync(cached, zip)
  return zip
}

mkdirSync(output, { recursive: true })
for (const theme of themes) {
  writeFileSync(resolve(output, `${theme.id}.zip`), await load(theme))
  console.log(`added theme ${theme.id} ${localDir ? '(local build)' : theme.version}`)
}
