/** What a person chooses in a table, then the request made of it (spec 052, FR-9, FR-10). */
import type {
  DataColumn,
  DataColumnKind,
  DataEach,
  DataFilter,
  DataMeasureKind,
  DataRequest,
  DataTest,
} from '../../lib/api'
import { formatCalendarDate } from '../../lib/format'

export const MAX_FILTERS = 5
export const MAX_MEASURES = 5

export type Period = 'all' | 'today' | 'week' | 'month' | 'last_month' | 'year' | 'dates'
export const PERIODS: Readonly<Record<Period, string>> = {
  all: 'Toutes les dates',
  today: "Aujourd'hui",
  week: 'Cette semaine',
  month: 'Ce mois',
  last_month: 'Mois dernier',
  year: 'Cette année',
  dates: 'Du… au…',
}

export const KIND_TESTS: Readonly<Record<DataColumnKind, readonly DataTest[]>> = {
  text: ['equal', 'different', 'contains', 'empty'],
  number: ['equal', 'different', 'at_least', 'at_most', 'empty'],
  date: ['equal', 'at_least', 'at_most', 'empty'],
  boolean: ['equal', 'empty'],
}
export const TEST_WORDS: Readonly<Record<DataTest, string>> = {
  equal: 'est',
  different: "n'est pas",
  contains: 'contient',
  at_least: 'à partir de',
  at_most: "jusqu'à",
  empty: 'est vide',
}
export const EACH_WORDS: Readonly<Record<DataEach, string>> = {
  value: 'chaque valeur',
  day: 'jour',
  week: 'semaine',
  month: 'mois',
  year: 'année',
}
export const MEASURE_WORDS: Readonly<Record<DataMeasureKind, string>> = {
  sum: 'Total',
  average: 'Moyenne',
  min: 'Minimum',
  max: 'Maximum',
}

/** One line of the form; `key`: its place, for React. */
export interface FilterLine {
  key: number
  column: string
  test: DataTest
  value: string
}
export interface MeasureLine {
  key: number
  does: DataMeasureKind
  column: string
}
export interface Choices {
  dateColumn: string | null
  period: Period
  from: string
  to: string
  filters: readonly FilterLine[]
  isSummary: boolean
  by: string
  each: DataEach
  measures: readonly MeasureLine[]
}

/** Numbers that name a row instead of measuring something: their total means nothing. */
const NAMES_A_ROW = /^(id|no|n°|nr|num|num[eé]ro|code|ref|r[eé]f[eé]rence|t[eé]l[eé]phone|ann[eé]e|mois|jour)$|^(id|num|code)_|_(id|no|num|code)$/i

export function startOf(columns: readonly DataColumn[]): Choices {
  const amount = columns.find(({ name, kind }) => kind === 'number' && !NAMES_A_ROW.test(name))
  return {
    dateColumn: columns.find(({ kind }) => kind === 'date')?.name ?? null,
    period: 'all',
    from: '',
    to: '',
    filters: [],
    isSummary: false,
    by: '',
    each: 'value',
    measures: amount === undefined ? [] : [{ key: 0, does: 'sum', column: amount.name }],
  }
}

const two = (n: number) => String(n).padStart(2, '0')
const dayOf = (date: Date) =>
  `${String(date.getFullYear()).padStart(4, '0')}-${two(date.getMonth() + 1)}-${two(date.getDate())}`

/** First and last days, both included, on the calendar of the person; the week starts on Monday. */
export function daysOf(period: Exclude<Period, 'all' | 'dates'>, now: Date): [string, string] {
  const [year, month, day] = [now.getFullYear(), now.getMonth(), now.getDate()]
  switch (period) {
    case 'today':
      return [dayOf(now), dayOf(now)]
    case 'week': {
      const monday = day - ((now.getDay() + 6) % 7)
      return [dayOf(new Date(year, month, monday)), dayOf(new Date(year, month, monday + 6))]
    }
    case 'month':
      return [dayOf(new Date(year, month, 1)), dayOf(new Date(year, month + 1, 0))]
    case 'last_month':
      return [dayOf(new Date(year, month - 1, 1)), dayOf(new Date(year, month, 0))]
    case 'year':
      return [dayOf(new Date(year, 0, 1)), dayOf(new Date(year, 11, 31))]
  }
}

/** The one of the browser, which says what a day is; the server takes a region or UTC. */
export function myTimezone(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
  return /^[A-Z][A-Za-z_]+\//.test(zone) ? zone : 'UTC'
}

/** How many filters the period takes among the five. */
export function periodFilters({ dateColumn, period }: Choices): number {
  return dateColumn === null || period === 'all' ? 0 : 2
}

/** A filter on this column, as it starts. */
export function filterOn({ name, kind }: DataColumn): Omit<FilterLine, 'key'> {
  return { column: name, test: KIND_TESTS[kind][0], value: kind === 'boolean' ? 'oui' : '' }
}

export function requestOf(tableId: string, choices: Choices, now: Date): DataRequest {
  const { dateColumn, period, isSummary, by, each, measures } = choices
  const filters: DataFilter[] = []
  if (dateColumn !== null && period !== 'all') {
    const [from, to] = period === 'dates' ? [choices.from, choices.to] : daysOf(period, now)
    if (from !== '') filters.push({ column: dateColumn, test: 'at_least', values: [from] })
    if (to !== '') filters.push({ column: dateColumn, test: 'at_most', values: [to] })
  }
  for (const { column, test, value } of choices.filters) {
    filters.push({ column, test, values: test === 'empty' ? [] : [value] })
  }
  const summary = isSummary
    ? {
        by: by === '' ? [] : [{ column: by, each }],
        measures: measures.map(({ does, column }) => ({ does, column })),
      }
    : null
  return { table_id: tableId, filters, summary, timezone: myTimezone() }
}

const DAY = /^\d{4}-\d{2}-\d{2}$/
const written = (value: string) => (DAY.test(value) ? formatCalendarDate(value) : value)

/** The request in words, as it was made: names and values are untrusted, plain text. */
export function requestWords({ filters, summary }: DataRequest): string[] {
  const lines: string[] = []
  filters.forEach(({ column, test, values }, at) => {
    const value = values.map(written).join(' ou ')
    const isDay = values.length > 0 && values.every((one) => DAY.test(one))
    const [before, next] = [filters[at - 1], filters[at + 1]]
    const goesOn = (one?: DataFilter) => isDay && one?.column === column
    if (test === 'at_most' && goesOn(before) && before.test === 'at_least') return // said with it
    if (test === 'at_least' && goesOn(next) && next.test === 'at_most') {
      lines.push(`${column} : du ${value} au ${next.values.map(written).join()}`)
    } else if (isDay && test === 'at_least') lines.push(`${column} : à partir du ${value}`)
    else if (isDay && test === 'at_most') lines.push(`${column} : jusqu'au ${value}`)
    else if (test === 'equal') lines.push(`${column} : ${value}`)
    else lines.push(`${column} : ${TEST_WORDS[test]} ${value}`.trim())
  })
  if (summary !== null) {
    const measures = summary.measures.map(({ does, column }) => `${MEASURE_WORDS[does]} de ${column}`)
    const by = summary.by.map(({ column, each }) =>
      each === 'value' ? column : `${column} (${EACH_WORDS[each]})`,
    )
    lines.push(
      `Résumé : ${[...measures, 'nombre de lignes'].join(', ')}${by.length === 0 ? '' : `, par ${by.join(', ')}`}`,
    )
  }
  return lines
}
