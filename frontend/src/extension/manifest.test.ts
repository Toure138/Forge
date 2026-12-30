// @vitest-environment node
import { createHash } from 'node:crypto'
import { type Rolldown, build } from 'vite'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { EXTENSION_ID } from '../lib/copilotExtension'
import { PUBLIC_KEY, forgeOrigin, manifest } from './manifest'

/** Written by hand (ADR-0027): a right added to the code is a right to add here, and an ADR. */
const EXPECTED = {
  manifest_version: 3,
  name: 'Forge',
  version: '1.0.0',
  key: PUBLIC_KEY,
  minimum_chrome_version: '116',
  icons: { 128: 'icon.png' },
  action: { default_title: 'Forge' },
  commands: { _execute_action: { suggested_key: { default: 'Alt+Shift+F' } } },
  background: { service_worker: 'background.js', type: 'module' },
  side_panel: { default_path: 'panel.html' },
  permissions: ['activeTab', 'scripting', 'sidePanel', 'storage'],
  host_permissions: ['https://forge.example.com/*'],
  optional_host_permissions: ['https://*/*', 'http://localhost/*', 'http://127.0.0.1/*'],
  externally_connectable: { matches: ['https://forge.example.com/*'] },
  incognito: 'not_allowed',
  content_security_policy: {
    extension_pages:
      "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:;" +
      " connect-src https://forge.example.com; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  },
}

describe('manifeste de l’extension (AC-2, AC-8, AC-9)', () => {
  it('ne demande que les droits prévus', () => {
    expect(manifest('https://forge.example.com')).toEqual(EXPECTED)
  })

  it("l'identifiant connu de Forge vient de la clé publique", () => {
    const digest = createHash('sha256').update(Buffer.from(PUBLIC_KEY, 'base64')).digest('hex')
    const id = [...digest.slice(0, 32)].map((c) => String.fromCharCode(97 + parseInt(c, 16))).join('')
    expect(EXTENSION_ID).toBe(id)
  })

  it.each([
    [undefined, 'http://localhost:5173'],
    ['https://forge.example.com/', 'https://forge.example.com'],
    ['http://127.0.0.1:5173', 'http://127.0.0.1:5173'],
  ])('adresse de Forge admise : %s', (given, origin) => {
    expect(forgeOrigin(given)).toBe(origin)
  })

  it.each(['http://forge.example.com', 'ftp://localhost', 'https://forge.example.com/app', 'forge'])(
    'adresse de Forge refusée : %s',
    (given) => {
      expect(() => forgeOrigin(given)).toThrow()
    },
  )
})

describe('extension construite', () => {
  let files: Rolldown.RolldownOutput['output']
  beforeAll(async () => {
    vi.stubEnv('NODE_ENV', 'production')
    vi.stubEnv('FORGE_ORIGIN', 'https://forge.example.com')
    const result = await build({
      configFile: `${import.meta.dirname}/../../vite.extension.config.ts`,
      logLevel: 'silent',
      build: { write: false },
    })
    files = ((Array.isArray(result) ? result[0] : result) as Rolldown.RolldownOutput).output
  }, 120_000)

  it('a ses fichiers, et n’appelle que ce Forge', () => {
    const names = files.map((file) => file.fileName)
    expect(names).toEqual(
      expect.arrayContaining(['manifest.json', 'panel.html', 'background.js', 'icon.png']),
    )
    const all = files
      .map((file) => (file.type === 'chunk' ? file.code : Buffer.from(file.source).toString()))
      .join('\n')
    expect(all).toContain('https://forge.example.com')
    expect(all).not.toContain('localhost:5173/api')
  })

  it('le service de fond ne contient aucune lecture de page', () => {
    const worker = files.find((file) => file.fileName === 'background.js')
    if (worker?.type !== 'chunk') throw new Error('No worker.')
    const loaded = files.filter((f) => f.type === 'chunk' && worker.imports.includes(f.fileName))
    for (const chunk of [worker, ...loaded]) {
      if (chunk.type === 'chunk') expect(chunk.code).not.toMatch(/executeScript|innerText|react/i)
    }
  })
})
