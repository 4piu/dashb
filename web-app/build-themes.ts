// Builds every folder in theme/ that has a public/theme.json into its own complete
// package in dist/theme/<id>/, sharing no files with the others or the selector.
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'

const webApp = fileURLToPath(new URL('.', import.meta.url))

for (const folder of readdirSync(resolve(webApp, 'theme'))) {
  const root = resolve(webApp, 'theme', folder)
  const manifest = resolve(root, 'public/theme.json')
  if (!existsSync(manifest)) {
    continue
  }
  const { id } = JSON.parse(readFileSync(manifest, 'utf8'))
  await build({
    configFile: resolve(webApp, 'vite.config.ts'),
    root,
    logLevel: 'warn',
    build: { outDir: resolve(webApp, 'dist/theme', id), emptyOutDir: true },
  })
  console.log(`built theme ${id}`)
}
