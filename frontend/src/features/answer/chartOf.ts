import type { AnswerBlock, Chart, ChartBlock, ChartView } from '../../lib/api'
import { hiddenMadeVisible } from './invisible'
import type { Inline, TableBlock } from './readAnswer'
import { cellText } from './tableText'

/** The limits of the server (`schemas/answer_blocks.py`), checked again (FR-22). */
const MAX_ROWS = 30
const MAX_SERIES = 4
const MAX_COLUMNS = 20
const MAX_INDICATORS = 6
const MAX_NAME_LENGTH = 200

export interface Value {
  /** As the answer writes it: the only thing that the screen says. */
  text: string
  /** Given by the server, for the size and the place of a drawing. Never read here. */
  value: number
}

/** A column of the table. */
export interface Series {
  column: number
  name: string
  sources: readonly number[]
  /** By row of the table. A row without a number is absent: it is not a zero. */
  values: ReadonlyMap<number, Value>
}

export interface DrawnChart {
  views: readonly ChartView[]
  /** Of the same unit. */
  series: readonly Series[]
}

export interface DrawnRow {
  name: string
  /** A number of days, for a curve: only the distances count. */
  day?: number
}

/** All that is needed to draw. Its texts come from the table on the screen: plain text only. */
export interface Drawing {
  /** The header of the names; empty if it has no words. */
  label: string
  /** Where its numbers were found. */
  origin: ChartBlock['origin']
  /** By row of the table, in its order. */
  rows: ReadonlyMap<number, DrawnRow>
  /** The names of the rows of a total, which are not drawn (FR-12). */
  leftOut: readonly string[]
  charts: readonly DrawnChart[]
}

export type ChartOf =
  /** The block is malformed, or does not go with this table. */
  | { state: 'invalid' }
  | {
      state: 'read'
      /** Without any chart, there is only something to say. */
      drawing: Drawing
      /** The columns where a number is not in its source (FR-7). */
      notFound: readonly string[]
      tooLarge: boolean
    }

/** Each has its button beside the table. */
export type ChartKind = 'graph' | 'indicators'

export const isOf = (kind: ChartKind) => (view: ChartView) =>
  (view === 'indicators') === (kind === 'indicators')

/** Those of `charts` that are seen as `kind`. */
export const chartsOf = (charts: readonly DrawnChart[], kind: ChartKind) =>
  charts.filter(({ views }) => views.some(isOf(kind)))

const INVALID: ChartOf = { state: 'invalid' }
const DAY_MS = 86_400_000

/**
 * What can be drawn from `table` with the block that the server gives for its line (spec 027, plan
 * P2). The server reads the answer with its own reader: nothing is drawn unless every cell of the
 * block is, sign for sign, the one of the table on the screen. So a number drawn is always written.
 */
export function chartOf(table: TableBlock, block: AnswerBlock): ChartOf {
  if (block.state === 'invalid' || !isCoherent(block) || !isOfTable(block, table)) return INVALID
  const { left_out, days } = block
  const isTooLarge =
    table.header.length > MAX_COLUMNS || table.rows.length - left_out.length > MAX_ROWS
  const charts = isTooLarge ? [] : block.charts.filter((chart) => isReadable(chart, block, table))
  const rowName = (row: number) => shownText(rawText(table, row, 0)) || `Ligne ${row + 1}`
  const columnName = (column: number) =>
    shownText(cellText(table.header[column])) || `Colonne ${column + 1}`
  const dayOf = new Map(days?.map(({ row, day }) => [row, Date.parse(day) / DAY_MS]))

  return {
    state: 'read',
    drawing: {
      origin: block.origin,
      label: shownText(cellText(table.header[0])),
      rows: new Map(drawnRows(block).map((row) => [row, { name: rowName(row), day: dayOf.get(row) }])),
      leftOut: left_out.map(rowName),
      charts: charts.map(({ views, columns }) => ({
        views,
        series: columns.map(({ column, sources, cells }) => ({
          column,
          name: columnName(column),
          sources,
          values: new Map(
            cells.flatMap(({ row, text, value }): [number, Value][] =>
              text === null ? [] : [[row, { text: spacedOut(shownText(text)), value: Number(value) }]],
            ),
          ),
        })),
      })),
    },
    notFound: block.not_found.map(columnName),
    tooLarge: block.too_large || charts.length < block.charts.length,
  }
}

const rawText = (table: TableBlock, row: number, column: number) =>
  cellText(table.rows[row][column] ?? [])

/** What a text hides is seen, as in a code (FR-26). */
const shownText = (text: string) =>
  hiddenMadeVisible(text)
    .map((piece) => piece.text)
    .join('')

/** « 1030000 » is read « 1 030 000 »: the same number, in groups of three. */
const spacedOut = (text: string) =>
  /^\d{5,}$/.test(text) ? text.replace(/\B(?=(\d{3})+$)/g, '\u202f') : text

/** The rows but those of a total. */
const drawnRows = ({ rows, left_out }: ChartBlock) =>
  Array.from({ length: rows }, (_, row) => row).filter((row) => !left_out.includes(row))

/** The rules of `AnswerBlock` on the server, its limits aside. */
function isCoherent(block: ChartBlock): boolean {
  const { charts, days, left_out, not_found } = block
  if (block.id !== `table-${block.line}`) return false
  if ((block.state === 'ready') !== charts.length > 0) return false
  if (block.origin !== 'sources' && not_found.length > 0) return false
  if (charts.length === 0 && not_found.length === 0 && !block.too_large) return false
  if (!areWithin(left_out, 0, block.rows) || !areWithin(not_found, 1, block.columns)) return false

  const rows = drawnRows(block)
  const columns = charts.flatMap((chart) => chart.columns)
  const places = columns.map(({ column }) => column).sort((a, b) => a - b)
  if (!areWithin(places, 1, block.columns)) return false
  if (places.some((column) => not_found.includes(column))) return false
  for (const { views, columns: series } of charts) {
    if (views.length === 0 || new Set(views).size !== views.length) return false
    if (series.length === 0 || !isAscending(series.map(({ column }) => column))) return false
  }
  for (const { sources, cells } of columns) {
    if (sources.length > 0 !== (block.origin === 'sources') || !isAscending(sources)) return false
    if (!areSame(cells.map(({ row }) => row), rows)) return false
    if (cells.every(({ value }) => value === null)) return false
  }

  const views = new Set(charts.flatMap((chart) => chart.views))
  if (views.has('curve') !== (days !== null)) return false
  if (days !== null) {
    if (!areSame(days.map(({ row }) => row), rows)) return false
    if (new Set(days.map(({ day }) => day)).size !== days.length) return false
  }
  return !views.has('indicators') || (block.columns === 2 && rows.length <= MAX_INDICATORS)
}

/** Whether the block says what `table` shows. */
function isOfTable({ rows, columns, charts, days }: ChartBlock, table: TableBlock): boolean {
  if (rows !== table.rows.length || columns !== table.header.length) return false
  // A number of source opens it only where the answer has it, once verified.
  const written = sourcesOf([table.header, ...table.rows].flat(2))
  return (
    (days ?? []).every(({ row, text }) => text === rawText(table, row, 0)) &&
    charts
      .flatMap((chart) => chart.columns)
      .every(
        ({ column, sources, cells }) =>
          sources.every((n) => written.has(n)) &&
          cells.every(({ row, text }) => {
            const cell = rawText(table, row, column)
            // Said to be without any number: it must not have one.
            return text === null ? !/\p{Nd}/u.test(cell) : text === cell
          }),
      )
  )
}

function sourcesOf(nodes: readonly Inline[], found = new Set<number>()): Set<number> {
  for (const node of nodes) {
    if (node.type === 'source') found.add(node.n)
    else if ('children' in node) sourcesOf(node.children, found)
  }
  return found
}

function isReadable({ columns }: Chart, block: ChartBlock, table: TableBlock): boolean {
  const names = [
    cellText(table.header[0]),
    ...columns.map(({ column }) => cellText(table.header[column])),
    ...drawnRows(block).map((row) => rawText(table, row, 0)),
  ]
  return columns.length <= MAX_SERIES && names.every((name) => [...name].length <= MAX_NAME_LENGTH)
}

const isAscending = (places: readonly number[]) =>
  places.every((place, i) => i === 0 || places[i - 1] < place)

const areWithin = (places: readonly number[], start: number, end: number) =>
  isAscending(places) && places.every((place) => start <= place && place < end)

const areSame = (a: readonly number[], b: readonly number[]) =>
  a.length === b.length && a.every((place, i) => place === b[i])
