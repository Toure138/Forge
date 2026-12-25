import { HOLDS_TO_THE_WORD } from '../workflows/copyResult'
import { UNSEEN } from './invisible'
import { type Inline, plainText } from './readAnswer'

/*
 * A table as a text for a spreadsheet (FR-16, FR-17): its cells by `cellText`, then the whole.
 */

/**
 * The text of a cell as the screen shows it, without its form nor its source numbers, nor the space
 * that came before them. A number in brackets in a code is not a source: it stays.
 */
export function cellText(cell: readonly Inline[]): string {
  let text = ''
  /** The space taken away before a number: given back if two words would touch. */
  let space = ''
  const add = (nodes: readonly Inline[]) => {
    for (const node of nodes) {
      if (node.type === 'source') {
        const kept = text.trimEnd()
        space ||= text.slice(kept.length)
        text = kept
      } else if ('children' in node) {
        add(node.children)
      } else {
        const part = plainText([node])
        text += HOLDS_TO_THE_WORD.test(part) ? part : space + part
        space = ''
      }
    }
  }
  add(cell)
  return text.trim()
}

/** To paste: columns separated by tabs. */
export function tableAsText(rows: readonly (readonly string[])[]): string {
  return written(rows, '\t', '\n')
}

/** To export. A spreadsheet set in French expects `;` (H5), and reads UTF-8 only after a mark. */
export function tableAsCsv(rows: readonly (readonly string[])[]): string {
  return `\ufeff${written(rows, ';', '\r\n')}`
}

function written(rows: readonly (readonly string[])[], separator: string, end: string): string {
  return rows
    .map((row) => row.map((cell) => quoted(harmless(cell), separator)).join(separator))
    .join(end)
}

const LEADING_UNSEEN = new RegExp(`^[${UNSEEN}]+`, 'u')

/** The signs that start a formula, `−` included. NFKC brings the other widths back to these. */
const STARTS_A_FORMULA = /^[=+\-@\u2212]/

/** Digits with their separators, and at most a currency or a percentage: nothing to work out. */
const SIGNED_NUMBER = /^[+\-\u2212][ \u00a0\u202f]?\p{Sc}?\d[\d., \u00a0\u202f]*[%\p{Sc}]?$/u

/**
 * The cell, never read as a formula: an apostrophe first makes it a text. What nobody sees at its
 * start does not hide the sign that follows, since a spreadsheet may drop it.
 */
function harmless(cell: string): string {
  const seen = cell.replace(LEADING_UNSEEN, '')
  if (!STARTS_A_FORMULA.test(seen.slice(0, 1).normalize('NFKC'))) return cell
  // « - » alone often means « none ».
  return seen === '-' || SIGNED_NUMBER.test(seen) ? cell : `'${cell}`
}

function quoted(cell: string, separator: string): string {
  const alone = !cell.includes(separator) && !/["\r\n]/.test(cell)
  return alone ? cell : `"${cell.replaceAll('"', '""')}"`
}
