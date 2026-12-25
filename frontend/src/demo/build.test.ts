// @vitest-environment node
import { gzipSync } from 'node:zlib'
import { type InlineConfig, type Rolldown, build } from 'vite'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { SAMPLES } from './samples'

/** Built as Forge is delivered, but nothing is written on the disk. */
async function built(config: InlineConfig['build'] = {}) {
  // Vitest says « test »: React would come with its help for developers.
  vi.stubEnv('NODE_ENV', 'production')
  const result = await build({ logLevel: 'silent', build: { ...config, write: false } })
  const { output } = (Array.isArray(result) ? result[0] : result) as Rolldown.RolldownOutput
  const chunks = output.filter((file) => file.type === 'chunk')
  const byName = new Map(chunks.map((chunk) => [chunk.fileName, chunk]))
  /** The files that `chunk` needs before it runs, itself included. */
  const withImports = (chunk: Rolldown.OutputChunk, seen = new Set<Rolldown.OutputChunk>()) => {
    if (seen.has(chunk)) return seen
    seen.add(chunk)
    for (const name of chunk.imports) {
      const imported = byName.get(name)
      if (imported !== undefined) withImports(imported, seen)
    }
    return seen
  }
  const entry = chunks.filter((chunk) => chunk.isEntry)
  return { output, chunks, first: entry.flatMap((chunk) => [...withImports(chunk)]) }
}

const modulesOf = (chunks: readonly Rolldown.OutputChunk[]) =>
  chunks.flatMap((chunk) => chunk.moduleIds).map((id) => id.replaceAll('\\', '/'))

describe('version livrée (AC-21, AC-22)', () => {
  let forge: Awaited<ReturnType<typeof built>>
  beforeAll(async () => {
    forge = await built()
  }, 120_000)

  it('la page de démonstration est absente de la version livrée', () => {
    expect(modulesOf(forge.chunks).filter((id) => id.includes('/src/demo/'))).toEqual([])
    expect(forge.output.map((file) => file.fileName).join('\n')).not.toMatch(/demo/)
    // What its page and its samples say, wherever it is.
    const all = forge.output
      .map((file) => (file.type === 'chunk' ? file.code : Buffer.from(file.source).toString()))
      .join('\n')
    expect(all).toContain('Ouvrir ce lien ?')
    for (const said of ['Affichage des réponses', 'virus.exe', SAMPLES[0].title]) {
      expect(all.includes(said), said).toBe(false)
    }
  })

  it('formules et couleurs hors du premier fichier', () => {
    const isLate = (id: string) => /\/node_modules\/.*\/(katex|lowlight|highlight\.js)\//.test(id)
    expect(modulesOf(forge.chunks).filter(isLate).length).toBeGreaterThan(2)
    expect(modulesOf(forge.first)).toContainEqual(expect.stringMatching(/answer\/Answer\.tsx$/))
    expect(modulesOf(forge.first).filter(isLate)).toEqual([])
  })

  it('dessins hors du premier fichier', () => {
    // Spec 027: loaded when a table is seen otherwise, and with nothing of the tests.
    const drawings = (chunks: readonly Rolldown.OutputChunk[]) =>
      modulesOf(chunks).filter((id) => id.includes('/answer/charts/'))
    expect(drawings(forge.chunks)).toContainEqual(expect.stringMatching(/charts\/Chart\.tsx$/))
    expect(drawings(forge.chunks)).not.toContainEqual(expect.stringMatching(/blockFor/))
    expect(modulesOf(forge.first)).toContainEqual(expect.stringMatching(/answer\/chartOf\.ts$/))
    expect(drawings(forge.first)).toEqual([])
  })

  it('poids ajouté sous la borne', async () => {
    // The answers alone, without React, which Forge already loads.
    const { first } = await built({
      rolldownOptions: {
        input: 'src/features/answer/Answer.tsx',
        external: /^react(-dom)?(\/|$)/,
        preserveEntrySignatures: 'strict',
      },
    })
    const weight = gzipSync(first.map((chunk) => chunk.code).join('\n')).length
    expect(weight).toBeGreaterThan(10_000)
    expect(weight).toBeLessThan(40_000)
  }, 120_000)
})
