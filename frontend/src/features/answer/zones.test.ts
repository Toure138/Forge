import { describe, expect, it } from 'vitest'
import cases from './zones.cases.json'
import { readZones } from './zones'

/** The pieces of a text, as the shared file writes them (its format: `test_zones.py`). */
function partsOf(text: string): string[][] {
  const parts: string[][] = []
  let at = 0
  for (const { kind, start, end } of readZones(text)) {
    parts.push(['text', text.slice(at, start)], [kind, text.slice(start, end)])
    at = end
  }
  parts.push(['text', text.slice(at)])
  return parts.filter(([, piece]) => piece !== '')
}

describe('readZones', () => {
  it('mêmes cas que le serveur', () => {
    const wrong = cases.flatMap(({ name, parts }) => {
      const read = partsOf(parts.map(([, piece]) => piece).join(''))
      return JSON.stringify(read) === JSON.stringify(parts) ? [] : [{ name, read, parts }]
    })
    expect(wrong).toEqual([])
    expect(cases.length).toBeGreaterThan(400)
  })

  it('un texte hostile est lu en un temps proportionnel à sa taille', () => {
    // Wide: only a time that explodes fails. The server has the same test, with more texts.
    const patterns = ['`', '`a``', '`\n\n', '```a\n', '> ', '- `', '$', '$x', '$$x ', '\\$', '\\[ ', '\n']
    const runs = Array.from({ length: 400 }, (_, i) => '`'.repeat(i + 1)).join(' ')
    for (const pattern of patterns) {
      const text = pattern.repeat(100_000).slice(0, 100_000)
      const started = performance.now()
      readZones(`x${text}$$`)
      readZones(runs + text)
      expect(performance.now() - started, JSON.stringify(pattern)).toBeLessThan(5_000)
    }
  }, 60_000)
})
