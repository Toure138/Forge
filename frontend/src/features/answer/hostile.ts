/**
 * What micromark reads in a time out of proportion with the length (spec 025, AC-21; measured in
 * the Journal of T005): signs of emphasis that nothing closes, each compared with all those before
 * it, brackets, containers (quotations, lists) opened and closed again and again, and, with the
 * extensions of GFM together, thousands of lines in one paragraph. A text beyond these
 * limits is not read at all: nobody writes one, and a trapped document may dictate it.
 */
const MAX_LENGTH = 100_000
/** The sum, over the paragraphs, of the square of the signs in each. */
const MAX_EMPHASIS_COST = 10_000_000
const MAX_CONTAINERS = 1_500
const MAX_BRACKETS = 3_000
/** 6,000 lines are read in 0.4 s, 12,000 in 6.5 s (spec 027, Journal of T027). */
const MAX_PARAGRAPH_LINES = 3_000

/** The marks of quotations and lists at the start of a line. No part can match in two ways. */
export const HEAD = /^[ \t]*(?:(?:>|(?:[-*+]|\d{1,9}[.)])(?=[ \t]|$))[ \t]*)*/
const MARK = />|[-*+]|\d+[.)]/g
const EMPHASIS = /\*+|_+|~+/g

export function isTooCostly(text: string): boolean {
  if (text.length > MAX_LENGTH || (text.match(/\]/g)?.length ?? 0) > MAX_BRACKETS) return true
  let emphasisCost = 0
  let signs = 0
  let containers = 0
  let lines = 0
  let previousHead = ''
  for (const line of text.split(/\r\n|\r|\n/)) {
    const head = HEAD.exec(line)?.[0] ?? ''
    if (head.length === line.length) {
      // A blank line, inside a container or not: the paragraph ends.
      emphasisCost += signs * signs
      signs = 0
      lines = 0
    } else if (++lines > MAX_PARAGRAPH_LINES) {
      return true
    }
    const marks = head.match(MARK) ?? []
    // The same line start goes on with the same containers, but a list inside opens each time.
    containers += head === previousHead ? marks.slice(1).filter((mark) => mark !== '>').length : marks.length
    previousHead = line.trim() === '' ? '' : head
    signs += countSigns(line, head.length)
  }
  return containers > MAX_CONTAINERS || emphasisCost + signs * signs > MAX_EMPHASIS_COST
}

const isBlank = (char: string) => char.trim() === ''
const isWord = (char: string) => /[\p{L}\p{N}]/u.test(char)

/** The signs that may open or close an emphasis: neither « 2 * 3 » nor « snake_case ». */
function countSigns(line: string, start: number): number {
  let count = 0
  EMPHASIS.lastIndex = start
  for (let found = EMPHASIS.exec(line); found !== null; found = EMPHASIS.exec(line)) {
    const before = line.charAt(found.index - 1)
    const after = line.charAt(EMPHASIS.lastIndex)
    if (isBlank(before) && isBlank(after)) continue
    if (found[0].startsWith('_') && isWord(before) && isWord(after)) continue
    count++
  }
  return count
}

/** What the formulas of one answer may cost, in signs: beyond, KaTeX blocks the page for seconds. */
const MAX_FORMULAS_COST = 20_000
/** `$x$` alone makes a dozen elements: 500 of them at most. */
const MIN_FORMULA_COST = 40
/** A cell of a matrix, even empty, or an arrow of a diagram makes many more elements than a letter. */
const CELL_COST = 10
/** So does what is set apart from its line, a prime, an exponent, an index, and any command. */
const APART_COST = 2
/** A letter with its accents, `²`, `₂`: up to 34 elements, when `x` or `+` makes 4 at most. */
const NOT_ASCII_COST = 9
/** What the definitions of a formula may add to its cost (`katex.ts`). */
export const MAX_ADDED_COST = 10_000
export const DEFINES = /\\(?:[gex]?def|let|futurelet|(?:new|renew|provide)command)(?![A-Za-z@])/

/** What a formula costs to draw, in signs: about the elements that KaTeX makes for it. */
export function drawingCost(formula: string): number {
  const count = (sign: RegExp) => formula.match(sign)?.length ?? 0
  return (
    formula.length +
    CELL_COST * count(/[&@]/g) +
    APART_COST * count(/['^_\\]/g) +
    NOT_ASCII_COST * count(/[\u0080-\uffff]/g)
  )
}

/**
 * Tells, for each formula of an answer in order, whether it may still be drawn. The start of an
 * answer decides alone: a formula already drawn stays so while the rest arrives.
 */
export function formulaBudget(): (formula: string) => boolean {
  let left = MAX_FORMULAS_COST
  return (formula) => {
    const added = DEFINES.test(formula) ? MAX_ADDED_COST : 0
    const cost = Math.max(MIN_FORMULA_COST, drawingCost(formula), added)
    if (cost > left) return false
    left -= cost
    return true
  }
}
