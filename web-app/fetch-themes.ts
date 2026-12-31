// Puts the stock themes listed in stock-themes.json into dist/theme/<id>/. They come from
// https://github.com/4piu/dashb-themes, and downloads are kept for the next build.
//
// To bundle themes built locally instead, run `bun run pack` in dashb-themes and set
// DASHB_THEMES_DIR to its `out` folder.
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { unzipSync } from 'fflate'

type StockTheme = { id: string; version: string; url: string; sha256: string }

const webApp = fileURLToPath(new URL('.', import.meta.url))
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

for (const theme of themes) {
  const files = unzipSync(await load(theme))
  const { id, version } = JSON.parse(new TextDecoder().decode(files['theme.json']))
  if (id !== theme.id || (version !== theme.version && !localDir)) {
    throw new Error(`Expected ${theme.id} ${theme.version}, but the package is ${id} ${version}`)
  }
  const folder = resolve(webApp, 'dist/theme', id)
  for (const [name, content] of Object.entries(files)) {
    const path = resolve(folder, name)
    if (!path.startsWith(folder + sep)) {
      throw new Error(`${id} has an unsafe path: ${name}`)
    }
    if (!name.endsWith('/')) {
      mkdirSync(dirname(path), { recursive: true })
      writeFileSync(path, content)
    }
  }
  console.log(`added theme ${id} ${version}${localDir ? ' (local build)' : ''}`)
}
