import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { type Plugin, defineConfig } from 'vite'
import { forgeOrigin, manifest } from './src/extension/manifest.ts'

/**
 * The browser copilot (spec 042, plan P8), built into `dist-extension/`:
 *
 *     pnpm build:extension                                   # for http://localhost:5173
 *     $env:FORGE_ORIGIN = 'https://…'; pnpm build:extension   # for another Forge
 */
const root = join(import.meta.dirname, 'src/extension')
const origin = forgeOrigin(process.env.FORGE_ORIGIN)

const manifestFiles: Plugin = {
  name: 'forge-extension-manifest',
  generateBundle() {
    const source = `${JSON.stringify(manifest(origin), null, 2)}\n`
    this.emitFile({ type: 'asset', fileName: 'manifest.json', source })
    const icon = readFileSync(join(root, 'icon.png'))
    this.emitFile({ type: 'asset', fileName: 'icon.png', source: icon })
  },
}

export default defineConfig({
  root,
  // Relative: the pages of an extension have an address of their own.
  base: './',
  publicDir: false,
  define: { 'import.meta.env.FORGE_ORIGIN': JSON.stringify(origin) },
  plugins: [react(), tailwindcss(), manifestFiles],
  build: {
    outDir: join(import.meta.dirname, 'dist-extension'),
    emptyOutDir: true,
    // Its policy refuses a font or a script written in an address.
    assetsInlineLimit: 0,
    rolldownOptions: {
      input: { panel: join(root, 'panel.html'), background: join(root, 'service.ts') },
      output: {
        entryFileNames: ({ name }) => (name === 'background' ? 'background.js' : 'assets/[name]-[hash].js'),
      },
    },
  },
})
