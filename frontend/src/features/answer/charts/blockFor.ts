import type { ChartBlock, ChartView } from '../../../lib/api'
import { type TableBlock, readAnswer } from '../readAnswer'
import { cellText } from '../tableText'

/** For the tests and the demonstration page only: the block that the server would send for a table. */

export function tableOf(text: string, numbers: readonly number[] = [1, 2, 3]): TableBlock {
  const block = readAnswer(text, numbers)
    .map(({ block }) => block)
    .find((one) => one.type === 'table')
  if (block?.type !== 'table') throw new Error('No table')
  return block
}

interface Wanted {
  charts?: { views: ChartView[]; columns: number[]; sources?: number[] }[]
  /** One per row that is drawn. */
  days?: string[]
  leftOut?: number[]
  notFound?: number[]
  tooLarge?: boolean
}

/** `1 234,50 €` is 1234.50: enough for these made-up tables, never for Forge. */
const valueOf = (text: string) =>
  text.replace(/−/g, '-').replace(/[^\d,-]/g, '').replace(',', '.')

export function blockFor(
  table: TableBlock,
  { charts = [], days, leftOut = [], notFound = [], tooLarge = false }: Wanted,
): ChartBlock {
  const rows = table.rows.map((_, i) => i).filter((row) => !leftOut.includes(row))
  const text = (row: number, column: number) => cellText(table.rows[row][column] ?? [])
  return {
    version: 1,
    id: `table-${table.line}`,
    kind: 'chart',
    state: charts.length > 0 ? 'ready' : 'impossible',
    origin: 'sources',
    line: table.line,
    rows: table.rows.length,
    columns: table.header.length,
    charts: charts.map(({ views, columns, sources = [1] }) => ({
      views,
      columns: columns.map((column) => ({
        column,
        sources,
        cells: rows.map((row) => {
          const written = text(row, column)
          return /\d/.test(written)
            ? { row, text: written, value: valueOf(written) }
            : { row, text: null, value: null }
        }),
      })),
    })),
    days: days?.map((day, i) => ({ row: rows[i], text: text(rows[i], 0), day })) ?? null,
    left_out: leftOut,
    not_found: notFound,
    too_large: tooLarge,
  }
}
