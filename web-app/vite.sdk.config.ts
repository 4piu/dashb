import { defineConfig } from 'vite'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))

// Builds ../theme-sdk as the ES module Dashb serves at /sdk/v1.js. That address is
// part of the theme contract, so it can't change. Runs after the main build, so
// emptyOutDir must stay false.
export default defineConfig({
  build: {
    target: 'safari15',
    emptyOutDir: false,
    outDir: 'dist',
    lib: {
      entry: resolve(__dirname, '../theme-sdk/src/index.ts'),
      formats: ['es'],
      fileName: () => 'sdk/v1.js',
    },
  },
})
