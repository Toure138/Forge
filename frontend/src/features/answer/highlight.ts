/**
 * The colours of a code (spec 025, plan P6). Loaded on demand: only `CodeBlock` imports this file,
 * and never at the start. `lowlight` gives a tree, never HTML. Its engine is `highlight.js` 11.11,
 * with the grammars of a later version, where readings that could block the page are corrected.
 */
import bash from 'highlight.js/lib/languages/bash'
import cpp from 'highlight.js/lib/languages/cpp'
import css from 'highlight.js/lib/languages/css'
import go from 'highlight.js/lib/languages/go'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import python from 'highlight.js/lib/languages/python'
import rust from 'highlight.js/lib/languages/rust'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'
import { createLowlight } from 'lowlight'
import type { Grammar } from './languages'

export type Color = 'comment' | 'keyword' | 'string' | 'number' | 'name'

/** A part of a code, exactly as written. */
export interface Colored {
  text: string
  color?: Color
}

const GRAMMARS = {
  bash,
  cpp,
  css,
  go,
  java,
  javascript,
  json,
  python,
  rust,
  sql,
  typescript,
  xml,
  yaml,
} satisfies Record<Grammar, unknown>

const lowlight = createLowlight(GRAMMARS)

/** The names that the grammars give to the parts of a code. Any other keeps the colour around. */
const COLORS = new Map<string, Color>([
  ['comment', 'comment'],
  ['quote', 'comment'],
  ['doctag', 'comment'],
  ['keyword', 'keyword'],
  ['literal', 'keyword'],
  ['name', 'keyword'],
  ['selector-tag', 'keyword'],
  ['string', 'string'],
  ['regexp', 'string'],
  ['char', 'string'],
  ['number', 'number'],
  ['symbol', 'number'],
  ['bullet', 'number'],
  ['link', 'number'],
  ['title', 'name'],
  ['built_in', 'name'],
  ['type', 'name'],
  ['attr', 'name'],
  ['attribute', 'name'],
  ['meta', 'name'],
  ['selector-class', 'name'],
  ['selector-id', 'name'],
  ['selector-attr', 'name'],
  ['selector-pseudo', 'name'],
])

const MAX_LENGTH = 20_000
/**
 * Several grammars (Java, JavaScript, TypeScript, C++) read a word again from each of its letters:
 * one word of 20,000 letters would block the page for seconds. No code has one, except as data.
 */
const ENDLESS_WORD = /[\w$]{201}/

type Node = ReturnType<typeof lowlight.highlight>['children'][number]

/** `undefined` if the code is too long, or if the grammar fails: it is then shown without colour. */
export function highlight(code: string, grammar: Grammar): Colored[] | undefined {
  if (code.length > MAX_LENGTH || ENDLESS_WORD.test(code)) return undefined
  const parts: Colored[] = []
  try {
    flatten(lowlight.highlight(grammar, code, { prefix: '' }).children, undefined, parts)
  } catch {
    // Its message may quote the code: not logged.
    return undefined
  }
  // Colours never change a code: at the least doubt, there are none.
  return parts.map((part) => part.text).join('') === code ? parts : undefined
}

function flatten(nodes: readonly Node[], around: Color | undefined, parts: Colored[]): void {
  for (const node of nodes) {
    if (node.type === 'text') {
      const last = parts.at(-1)
      if (last !== undefined && last.color === around) last.text += node.value
      else parts.push(around === undefined ? { text: node.value } : { text: node.value, color: around })
    } else if (node.type === 'element') {
      const names = node.properties.className
      const name = Array.isArray(names) ? String(names[0]) : ''
      // What is computed inside a string is a code again.
      flatten(node.children, name === 'subst' ? undefined : (COLORS.get(name) ?? around), parts)
    }
  }
}
