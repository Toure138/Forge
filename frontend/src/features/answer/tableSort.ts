import type { Inline } from './readAnswer'
import { cellText } from './tableText'

/** As `aria-sort` says it. */
export type SortDirection = 'ascending' | 'descending'

/**
 * The rows of a table in the order of one column (spec 026, FR-16, FR-17), as their places in
 * `rows`. Numbers and dates by value if every cell that is filled has the same form, else texts.
 * Empty cells come last both ways; equal rows keep their order.
 */
export function sortedRows(
  rows: readonly (readonly (readonly Inline[])[])[],
  column: number,
  direction: SortDirection,
): number[] {
  const cells = rows.map((row) => cellText(row[column] ?? []))
  const filled: number[] = []
  const empty: number[] = []
  cells.forEach((cell, row) => (EMPTY.test(cell) ? empty : filled).push(row))

  const texts = filled.map((row) => cells[row])
  const values = valuesOf(texts, readNumber) ?? valuesOf(texts, readDate)
  const value = new Map(filled.map((row, i) => [row, values?.[i] ?? 0]))
  const compare = (a: number, b: number) =>
    values === undefined
      ? COLLATOR.compare(cells[a], cells[b])
      : (value.get(a) ?? 0) - (value.get(b) ?? 0)
  // The comparison is reversed, not the list: equal rows stay as they were.
  filled.sort(direction === 'ascending' ? compare : (a, b) => compare(b, a))
  return [...filled, ...empty]
}

/** Nothing, or a dash alone: « none ». */
const EMPTY = /^[-\u2013\u2014]?$/

const COLLATOR = new Intl.Collator('fr', { sensitivity: 'base', numeric: true })

/** No number nor date is longer: a longer cell is not even looked at. */
const MAX_LENGTH = 40

/** `form`: the unit, or the order of the parts of a date. The whole column must share it. */
interface Value {
  value: number
  form: string
}

/** `undefined` as soon as a cell has another form, or none. */
function valuesOf(
  texts: readonly string[],
  read: (text: string) => Value | undefined,
): number[] | undefined {
  const values: number[] = []
  let form: string | undefined
  for (const text of texts) {
    const found = text.length > MAX_LENGTH ? undefined : read(text)
    if (found === undefined || (form ?? found.form) !== found.form) return undefined
    form = found.form
    values.push(found.value)
  }
  return values
}

/** A sign, a currency, digits, then a currency, a percentage or a short unit. */
const NUMBER =
  /^([+\-\u2212]?) ?(\p{L}{0,3}\p{Sc})? ?(\d[\d., ]*?) ?([\p{L}\p{Sc}%‰°][\p{L}\p{Sc}²³/]{0,11})?$/u
/** `1,234`: a thousand and more, or a little more than one? */
const AMBIGUOUS = /^[1-9]\d{0,2}[.,]\d{3}$/
const PLAIN = /^\d+(?:[.,]\d+)?$/
/** Groups of three, all with the same separator, then a decimal sign that is another one. */
const GROUPED = /^[1-9]\d{0,2}(?:([., ])\d{3})(?:\1\d{3})*(?:(?!\1)[.,]\d+)?$/

function readNumber(text: string): Value | undefined {
  const [, sign, before = '', digits, after = ''] = NUMBER.exec(text.replace(/[\u00a0\u202f]/g, ' ')) ?? []
  if (digits === undefined || AMBIGUOUS.test(digits)) return undefined
  const separator = PLAIN.test(digits) ? '' : GROUPED.exec(digits)?.[1]
  if (separator === undefined) return undefined
  const value = Number((separator === '' ? digits : digits.replaceAll(separator, '')).replace(',', '.'))
  return { value: sign === '-' || sign === '\u2212' ? -value : value, form: before + after }
}

const YEAR_FIRST = /^(\d{4})-(\d\d)-(\d\d)$/
const DAY_FIRST = /^(\d\d)\/(\d\d)\/(\d{4})$/

function readDate(text: string): Value | undefined {
  const yearFirst = YEAR_FIRST.exec(text)
  const [, a, b, c] = yearFirst ?? DAY_FIRST.exec(text) ?? []
  if (a === undefined) return undefined
  const [year, month, day] = (yearFirst === null ? [c, b, a] : [a, b, c]).map(Number)
  const date = new Date(0)
  date.setUTCFullYear(year, month - 1, day)
  // The 30th of February would be in March.
  if (date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return undefined
  return { value: date.getTime(), form: yearFirst === null ? 'day' : 'year' }
}
