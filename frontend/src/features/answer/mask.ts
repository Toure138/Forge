import { HEAD, formulaBudget } from './hostile'
import type { Inline } from './readAnswer'
import { type Zone, readZones } from './zones'

/** A part of an answer that Markdown must not read (spec 025, plan P2). */
interface Part {
  start: number
  end: number
  shown: Inline[]
}

/**
 * An answer whose formulas, source numbers and a few others are replaced by as many times one sign
 * that the text does not hold. The positions stay the same, so each part is found again.
 */
export interface Masked {
  original: string
  /** What Markdown reads. */
  text: string
  parts: readonly Part[]
  sign: string
}

/** `[1]`, or `[**1**]`: without its stars, it would look like a number the server has verified. */
const NUMBER = /\[([*_~]*)(\d+)([*_~]*)\]/
/** `2**3`: neither bold nor italic. */
const STARS = /(?<=\d)\*+(?=\d)/
/** In a formula, a sign with its backslash; in Markdown, this sign alone. */
const ESCAPE = /\\(?!\[\d+\])[$\\{}()[\],;:!|%&]/
/** The end of a paragraph, or what may open a formula. */
const LIMIT = /(?:\r\n|\r(?!\n)|\n)[ \t]*(?=[\r\n])|\$(?=\S)/
const MARK = new RegExp([NUMBER, STARS, ESCAPE, LIMIT].map(({ source }) => source).join('|'), 'g')
/** The address of a link whose text is a number: it stays text beside it (FR-21). */
const ADDRESS_BESIDE = /\([ \t]*<?https?:\/\/[^\s)]*\)?/iy

/**
 * A source comes from the text that the server has verified, at its place, never from a text
 * decoded or put in form by Markdown (FR-23): `numbers` are looked for here, and nowhere else.
 */
export function mask(text: string, numbers: readonly number[]): Masked {
  const zones = readZones(text)
  const parts: Part[] = []
  const known = new Map(numbers.map((n) => [String(n), n]))
  const mayDraw = formulaBudget()
  let at = 0
  // The end of the text closes the last part without a zone.
  for (const zone of [...zones, undefined]) {
    addMarks(text, at, zone?.start ?? text.length, known, parts)
    if (zone === undefined) break
    if (zone.kind === 'formula') parts.push(formula(text, zone, mayDraw))
    at = zone.end
  }

  const sign = parts.length === 0 ? undefined : absentSign(text)
  // Every sign is taken: nobody writes such a text. Without mask, a number is only text.
  if (sign === undefined) return { original: text, text, parts: [], sign: '' }
  let masked = ''
  let last = 0
  for (const { start, end } of parts) {
    masked += text.slice(last, start) + sign.repeat(end - start)
    last = end
  }
  return { original: text, text: masked + text.slice(last), parts, sign }
}

function formula(text: string, { start, end }: Zone, mayDraw: (formula: string) => boolean): Part {
  const written = withoutQuotationMarks(text, start, text.slice(start, end))
  return { start, end, shown: [{ type: mayDraw(written) ? 'formula' : 'text', text: written }] }
}

/** On several lines in a quotation, the `>` that starts each line is not a sign of the formula. */
function withoutQuotationMarks(text: string, start: number, formula: string): string {
  if (!/[\r\n]/.test(formula)) return formula
  // Each line is read back once: it opens one formula of several lines at most.
  let line = start
  while (line > 0 && !/[\r\n]/.test(text[line - 1])) line--
  const depth = HEAD.exec(text.slice(line, start))?.[0].match(/>/g)?.length ?? 0
  if (depth === 0) return formula
  return formula.replace(new RegExp(`(\\r\\n|\\r|\\n)(?:[ \\t]*>){1,${depth}}`, 'g'), '$1')
}

/**
 * The parts of a text without code nor formula. A formula without its end is a text like any other,
 * but it is shown as written: Markdown would take its backslashes away (FR-24, AC-11).
 */
function addMarks(
  text: string,
  from: number,
  to: number,
  known: ReadonlyMap<string, number>,
  parts: Part[],
): void {
  let inFormula = false
  MARK.lastIndex = from
  for (let found = MARK.exec(text); found !== null; found = MARK.exec(text)) {
    const start = found.index
    if (start >= to) return
    let end = start + found[0].length
    const [whole, before, digits, after] = found
    if (digits === undefined) {
      if (whole === '$' || whole === '\\(' || whole === '\\[') inFormula = true
      else if (/^[\r\n]/.test(whole)) inFormula = false
      const asWritten = whole.startsWith('*') || (inFormula && /^\\[^$]/.test(whole))
      if (asWritten) parts.push({ start, end, shown: [{ type: 'text', text: whole }] })
      continue
    }
    const formed = before !== '' || after !== ''
    ADDRESS_BESIDE.lastIndex = end
    const address = ADDRESS_BESIDE.exec(text)
    if (address !== null) end = Math.min(end + address[0].length, to)
    MARK.lastIndex = end
    const n = formed ? undefined : known.get(digits)
    // `[9]` alone is an ordinary text.
    if (n === undefined && !formed && address === null) continue
    const beside = text.slice(start + whole.length, end)
    parts.push({
      start,
      end,
      shown:
        n === undefined
          ? [{ type: 'text', text: whole + beside }]
          : [{ type: 'source', n }, ...(beside === '' ? [] : [{ type: 'text', text: beside } as const])],
    })
  }
}

const CODED_CHARACTER = /&#(?:x([\da-f]{1,6})|(\d{1,7}));/gi

/**
 * A Braille cell that `text` does not hold, nor writes with its code (`&#x28ff;`): Markdown would
 * decode it, and a false sign would take the place of a source. These cells have no other name.
 * Like the brackets and dollars it stands for, it is a sign: Markdown sees the same thing around
 * `**` and `_`. A letter would change them.
 */
function absentSign(text: string): string | undefined {
  const coded = new Set<number>()
  for (const [, hexadecimal, decimal] of text.matchAll(CODED_CHARACTER)) {
    coded.add(hexadecimal === undefined ? Number(decimal) : Number.parseInt(hexadecimal, 16))
  }
  // Not U+2800, the empty cell.
  for (let code = 0x28ff; code > 0x2800; code--) {
    const sign = String.fromCharCode(code)
    if (!coded.has(code) && !text.includes(sign)) return sign
  }
  return undefined
}

/** The first of the parts that starts at `start` or after. */
function firstPart(parts: readonly Part[], start: number): number {
  let low = 0
  let high = parts.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (parts[middle].start < start) low = middle + 1
    else high = middle
  }
  return low
}

/** Whether Markdown put a masked part between `start` and `end`. */
export function hasPart({ parts }: Masked, start: number, end: number): boolean {
  const part = parts[firstPart(parts, start)]
  return part !== undefined && part.start < end
}

/** The answer as it is written between `start` and `end`, with its sources and formulas. */
export function writtenBetween({ original, parts }: Masked, start: number, end: number): Inline[] {
  const shown: Inline[] = []
  let at = start
  for (let i = firstPart(parts, start); i < parts.length && parts[i].start < end; i++) {
    if (parts[i].start > at) shown.push({ type: 'text', text: original.slice(at, parts[i].start) })
    shown.push(...parts[i].shown)
    at = parts[i].end
  }
  if (at < end) shown.push({ type: 'text', text: original.slice(at, end) })
  return shown
}

/**
 * The parts back in `value`, the text that Markdown gives to a node that starts at `start`. This
 * text may be decoded, so shorter than what is written: the parts are found in order, by length.
 */
export function restored(masked: Masked, value: string, start: number): Inline[] {
  const { parts, sign } = masked
  if (sign === '' || !value.includes(sign)) return value === '' ? [] : [{ type: 'text', text: value }]
  const shown: Inline[] = []
  let part = firstPart(parts, start)
  let at = 0
  for (let i = value.indexOf(sign); i !== -1; i = value.indexOf(sign, at)) {
    if (i > at) shown.push({ type: 'text', text: value.slice(at, i) })
    shown.push(...parts[part].shown)
    at = i + parts[part].end - parts[part].start
    part++
  }
  if (at < value.length) shown.push({ type: 'text', text: value.slice(at) })
  return shown
}

/** The same for a code: the text alone, since a code holds neither source nor formula (FR-21). */
export function restoredText(masked: Masked, value: string, start: number): string {
  const { original, parts, sign } = masked
  if (sign === '' || !value.includes(sign)) return value
  let text = ''
  let part = firstPart(parts, start)
  let at = 0
  for (let i = value.indexOf(sign); i !== -1; i = value.indexOf(sign, at)) {
    text += value.slice(at, i) + original.slice(parts[part].start, parts[part].end)
    at = i + parts[part].end - parts[part].start
    part++
  }
  return text + value.slice(at)
}
