/// <reference types="node" />
import { readFileSync, readdirSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

/** One style everywhere (spec 016, FR-15 to FR-17): the colours are those of `index.css` only. */
const SRC = import.meta.dirname

const sources = readdirSync(SRC, { recursive: true, withFileTypes: true })
  .filter((f) => f.isFile() && /\.tsx?$/.test(f.name) && !/\.test\.tsx?$/.test(f.name))
  .map((f) => join(f.parentPath, f.name))

const PALETTE =
  'slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose'
const PROPERTY =
  'text|bg|border(?:-[lrtbxyse])?|divide|ring|outline|accent|caret|decoration|fill|stroke|from|via|to|shadow|placeholder'
const HARD_CODED = new RegExp(
  `(?<![\\w-])(?:${PROPERTY})-(?:(?:${PALETTE})-\\d+|white|black(?!/)|\\[(?:#|rgb|hsl|oklch|color:))`,
)

describe('un seul style (spec 016, AC-8)', () => {
  it('aucune couleur écrite en dur, aucun thème forcé en clair ; seul le voile des fenêtres est noir', () => {
    const wrong = sources.flatMap((path) =>
      readFileSync(path, 'utf-8')
        .split('\n')
        .flatMap((line, i) => {
          const found = HARD_CODED.exec(line)?.[0] ?? /theme-light/.exec(line)?.[0]
          return found === undefined ? [] : [`${relative(SRC, path)}:${i + 1} ${found}`]
        }),
    )
    expect(sources.length).toBeGreaterThan(100)
    expect(wrong).toEqual([])
    expect(readFileSync(join(SRC, 'index.css'), 'utf-8')).not.toMatch(/theme-light|--color-action/)
  })
})

/** « agent » said to a person: after a French word, or at the start of a text. */
const AGENT =
  /(?:\b(?:un|cet|ces|les|des|vos|votre|mes|par|quel|aucun|nouvel)\s|\b[ld]['’])agents?\b|["'`>]Agents?(?=[ <"'`])|« (?:agents?|chat|bases de connaissances)\b|"Chat"/i

describe('un seul mot (spec 050, AC-5)', () => {
  it("l'interface dit « assistant », jamais « agent »", () => {
    const wrong = sources.flatMap((path) =>
      readFileSync(path, 'utf-8')
        .split('\n')
        .flatMap((line, i) => {
          const found = /^\s*(?:\/|\*)/.test(line) ? undefined : AGENT.exec(line)?.[0]
          // A name of the code, such as `'agent'`, is not a text.
          return found === undefined || /^["'`>]agents?$/.test(found) ? [] : [`${relative(SRC, path)}:${i + 1}`]
        }),
    )
    expect(wrong).toEqual([])
  })
})

/** The two values of each colour of `index.css`; the same one twice when it has only one. */
const COLOURS = new Map(
  [
    ...readFileSync(join(SRC, 'index.css'), 'utf-8').matchAll(
      /--color-([\w-]+):\s*(?:light-dark\((#\w{6}),\s*(#\w{6})\)|(#\w{6}))/g,
    ),
  ].map(([, name, light, dark, both]) => [name, [light ?? both, dark ?? both]]),
)

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** The lowest of the themes asked for. */
function contrast(front: string, back: string, themes = [0, 1]): number {
  const ratios = themes.map((theme) => {
    const [a, b] = [front, back].map((name) => {
      const values = COLOURS.get(name)
      if (values === undefined) throw new Error(`Unknown colour: ${name}`)
      return luminance(values[theme])
    })
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
  })
  return Math.min(...ratios)
}

describe('contrastes, dans les deux thèmes (spec 016, AC-9)', () => {
  const texts = ['ink', 'muted', 'warn', 'danger', 'ok']
  it.each([
    ...texts.flatMap((text) => ['page', 'field', 'control'].map((back) => [text, back])),
    ['ink', 'desk'],
    ['muted', 'desk'],
    ['ink', 'control-hover'],
    ['on-brand', 'brand'],
    ['on-brand', 'brand-hover'],
    // The dark buttons, and those that take something away.
    ...['ink', 'muted', 'danger', 'warn'].map((back) => ['page', back]),
  ])('texte %s sur %s : 4,5:1', (text, back) => {
    expect(contrast(text, back)).toBeGreaterThanOrEqual(4.5)
  })

  it('le menu, toujours sombre', () => {
    for (const text of ['ink', 'muted', 'danger']) {
      expect(contrast(text, 'menu', [1])).toBeGreaterThanOrEqual(4.5)
    }
  })

  it.each([
    ['edge', 'page'],
    ['edge', 'field'],
    ['ink', 'page'],
    ['brand', 'page'],
  ])('contour %s sur %s : 3:1', (line, back) => {
    expect(contrast(line, back)).toBeGreaterThanOrEqual(3)
  })
})
