import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react-swc'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))

// `bun run dev` serves the web app itself and takes live data from a running
// Dashb server. Point DASHB_DEV_SERVER at it if it isn't on the default port.
const devServer = process.env.DASHB_DEV_SERVER ?? 'http://localhost:8080'

// Builds the theme selector. build-themes.ts reuses this for each theme.
export default defineConfig({
  base: './',
  build: {
    target: 'safari15',
    cssTarget: 'safari15',
    outDir: 'dist',
  },
  resolve: {
    // Same as `paths` in tsconfig.app.json.
    alias: { 'dashb-theme-sdk': resolve(__dirname, '../theme-sdk/src/index.ts') },
  },
  server: {
    proxy: {
      '/api': devServer,
      '/ws': { target: devServer, ws: true },
    },
  },
  plugins: [react()],
})
