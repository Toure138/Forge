/**
 * Where the codes and the formulas of an answer are (spec 025, plan P3, FR-19, FR-22): a number in
 * brackets there is `prix[1]` or `\sqrt[3]{x}`, never a source.
 *
 * The same rule as the server, `backend/app/agents/rag/zones.py`, where it is explained: both pass
 * the same cases (`zones.cases.json`). If they disagreed, a `[1]` written by the model would become
 * a false source: never change one of the three alone. Hence nothing here depends on what
 * JavaScript knows of Unicode (`\s`, `\p{…}`), and lengths count code points.
 */
export interface Zone {
  kind: 'block' | 'code' | 'formula'
  start: number
  /** Excluded. */
  end: number
}

const MAX_SHORT_FORMULA = 200

const END_OF_LINE = /\r\n|\r|\n/g
/** The marks of lists and quotations at the start of a line. */
const HEAD = /[ \t]*(?:(?:>|[-*+][ \t]|[0-9]{1,9}[.)][ \t])[ \t]*)*/y
const FENCE = /([ \t]*(?:(?:>|[-*+][ \t]|[0-9]{1,9}[.)][ \t])[ \t]*)*)(`{3,}|~{3,})([^\r\n]*)/y
const CLOSING_FENCE = /^([ \t>]*)(`{3,}|~{3,})[ \t]*$/
const MARK = /\r\n|\r|\n|\\+|`+|\$/g
/** At the end of the line before it. `\r` alone is never the first half of `\r\n`. */
const EMPTY_LINE = /(?:\r\n|\r(?!\n)|\n)[ \t]*(?=[\r\n])/g

const BLANK_INSIDE = /^[ \t\u00a0\u2000-\u200b\u202f\u205f\u3000]/
/** A letter, a digit or another dollar: see the server for these ranges. */
const HOLDS_OUTSIDE =
  /^[$0-9A-Za-z\u00c0-\u060b\u060d-\u061a\u061c-\u061e\u0620-\u1fff\u3040-\ud7ff]/
const ONE_LETTER = /^[A-Za-z\u0370-\u03ff]$/
const FORMULA_SIGN = /[\\^_]/
const DOUBLE_FORMULA_SIGN = /[\\^_=]/
const REST_OF_LINE_EMPTY = /^[ \t]*[\r\n]/

/** The codes and the formulas of `text`, in order. The time is proportional to its length. */
export function readZones(text: string): Zone[] {
  return new Reader(text).read()
}

/** The next match from `start`: each expression keeps its place in itself. */
function next(expression: RegExp, text: string, start: number): RegExpExecArray | null {
  expression.lastIndex = start
  return expression.exec(text)
}

/** The first place that `find` gives, remembered: it is asked for points from left to right. */
function remembered(find: (start: number) => number): (start: number) => number {
  let found = -1
  return (start) => {
    if (start > found) found = find(start)
    return found
  }
}

type Closing = '$$' | '$' | '\\]' | '\\)'
type Read = [zone: Zone | undefined, goesOnAt: number]

/** The length of the text stands for a place that does not exist. */
class Reader {
  private readonly text: string
  /** Where the runs of each number of backquotes start. */
  private readonly runs = new Map<number, number[]>()
  private readonly emptyLine: (start: number) => number
  private readonly closings: Record<Closing, (start: number) => number>
  /** Where the line being read starts, and where its first text does, once asked for. */
  private line = 0
  private lineText: number | undefined

  constructor(text: string) {
    this.text = text
    for (const { 0: run, index } of text.matchAll(/`+/g)) {
      const starts = this.runs.get(run.length)
      if (starts === undefined) this.runs.set(run.length, [index])
      else starts.push(index)
    }
    this.emptyLine = remembered((start) => next(EMPTY_LINE, text, start)?.index ?? text.length)
    const closing = (mark: Closing) => remembered((start) => this.findClosing(mark, start))
    this.closings = {
      $$: closing('$$'),
      $: closing('$'),
      '\\]': closing('\\]'),
      '\\)': closing('\\)'),
    }
  }

  read(): Zone[] {
    const zones: Zone[] = []
    let at = 0
    let startsLine = true
    for (;;) {
      if (startsLine) {
        this.line = at
        this.lineText = undefined
        const block = this.block(at)
        if (block !== undefined) {
          zones.push(block)
          at = block.end
        }
      }
      const mark = next(MARK, this.text, at)
      if (mark === null) return zones
      startsLine = mark[0].startsWith('\r') || mark[0].startsWith('\n')
      if (startsLine) {
        at = mark.index + mark[0].length
        continue
      }
      const [zone, goesOnAt] = this.inLine(mark[0], mark.index)
      if (zone !== undefined) zones.push(zone)
      at = goesOnAt
    }
  }

  /** The block whose first line starts at `start`. */
  private block(start: number): Zone | undefined {
    const { text } = this
    const opened = next(FENCE, text, start)
    if (opened === null) return undefined
    const [whole, before, fence, after] = opened
    if (fence.startsWith('`') && after.includes('`')) return undefined
    const first = start + before.length
    let line = this.endOfLine(start + whole.length)[1]
    while (line < text.length) {
      const [end, following] = this.endOfLine(line)
      const closed = CLOSING_FENCE.exec(text.slice(line, end))
      if (closed?.[2].startsWith(fence) && (before.includes('>') || !closed[1].includes('>'))) {
        return { kind: 'block', start: first, end }
      }
      line = following
    }
    return { kind: 'block', start: first, end: text.length }
  }

  /** The code or the formula that `mark` opens, if any, and where the reading goes on. */
  private inLine(mark: string, start: number): Read {
    const after = start + mark.length
    if (mark.startsWith('`')) return this.code(start, mark.length)
    if (mark === '$') {
      return this.text.startsWith('$$', start) ? this.doubleFormula(start) : this.shortFormula(start)
    }
    const protectedMark = mark.length % 2 === 1 ? this.text.charAt(after) : ''
    if (protectedMark === '[') return this.formula(after - 1, '\\]')
    if (protectedMark === '(') return this.formula(after - 1, '\\)')
    return [undefined, protectedMark === '`' || protectedMark === '$' ? after + 1 : after]
  }

  private code(start: number, size: number): Read {
    const after = start + size
    const run = firstFrom(this.runs.get(size) ?? [], after)
    if (run === undefined || this.emptyLine(after) < run) return [undefined, after]
    return [{ kind: 'code', start, end: run + size }, run + size]
  }

  private formula(start: number, closing: Closing): Read {
    const after = start + 2
    const end = this.closings[closing](after)
    if (end === this.text.length || this.emptyLine(after) < end) return [undefined, after]
    return [{ kind: 'formula', start, end: end + 2 }, end + 2]
  }

  /**
   * `$$…$$`, unless it looks like two prices (« Le Zinc ($$), la Table ($$) », the items of a list,
   * the rows of a table). On one line, it starts its line, or has `\`, `^`, `_`, `=` or a single
   * letter. On several, it starts its line, and has one of these signs or nothing after its first
   * dollars. No third dollar follows it.
   */
  private doubleFormula(start: number): Read {
    const { text } = this
    const read = this.formula(start, '$$')
    const [zone] = read
    if (zone === undefined) return read
    const content = text.slice(start + 2, zone.end - 2)
    const signed = DOUBLE_FORMULA_SIGN.test(content)
    const accepted = /[\r\n]/.test(content)
      ? (signed || REST_OF_LINE_EMPTY.test(content)) && this.startsItsLine(start)
      : signed || ONE_LETTER.test(content) || this.startsItsLine(start)
    return accepted && text[zone.end] !== '$' ? read : [undefined, start + 2]
  }

  /** Whether only marks of lists and quotations come before `start` on its line. */
  private startsItsLine(start: number): boolean {
    this.lineText ??= this.line + (next(HEAD, this.text, this.line)?.[0].length ?? 0)
    return start === this.lineText
  }

  /**
   * `$…$` on one line, short, no blank just inside, nothing that holds to it outside, and a content
   * that no amount has: `\`, `^` or `_`, or a single letter.
   */
  private shortFormula(start: number): Read {
    const { text } = this
    const after = start + 1
    const end = this.closings.$(after)
    // Two units at most for a code point: no need to read more.
    if (end === text.length || end === after || end - after > 2 * MAX_SHORT_FORMULA) {
      return [undefined, after]
    }
    const content = text.slice(after, end)
    if (
      [...content].length > MAX_SHORT_FORMULA ||
      /[\r\n]/.test(content) ||
      BLANK_INSIDE.test(content) ||
      BLANK_INSIDE.test(content.slice(-1)) ||
      HOLDS_OUTSIDE.test(text.charAt(start - 1)) ||
      HOLDS_OUTSIDE.test(text.charAt(end + 1)) ||
      !(FORMULA_SIGN.test(content) || ONE_LETTER.test(content))
    ) {
      return [undefined, after]
    }
    return [{ kind: 'formula', start, end: end + 1 }, end + 1]
  }

  /** Where the line that holds `start` ends, and where the next one starts. */
  private endOfLine(start: number): [end: number, following: number] {
    const found = next(END_OF_LINE, this.text, start)
    if (found === null) return [this.text.length, this.text.length]
    return [found.index, found.index + found[0].length]
  }

  /** The next `mark` that no backslash protects. */
  private findClosing(mark: Closing, start: number): number {
    const { text } = this
    for (let at = text.indexOf(mark, start); at !== -1; at = text.indexOf(mark, at + 1)) {
      let before = at
      while (before > 0 && text[before - 1] === '\\') before--
      if ((at - before) % 2 === 0) return at
    }
    return text.length
  }
}

/** The first of the sorted `places` that is not before `start`. */
function firstFrom(places: readonly number[], start: number): number | undefined {
  let low = 0
  let high = places.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (places[middle] < start) low = middle + 1
    else high = middle
  }
  return places[low]
}
