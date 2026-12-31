import type { PhotoTable } from '../../lib/api'

/** The table while the person checks it (spec 048, FR-11). */
export interface CheckedRow {
  key: number
  cells: { text: string; doubtful: boolean }[]
}
export interface CheckedTable {
  columns: string[]
  rows: CheckedRow[]
  incomplete: boolean
}

export function toCheck({ columns, rows, incomplete }: PhotoTable): CheckedTable {
  return { columns, rows: rows.map((cells, key) => ({ key, cells })), incomplete }
}

export const doubts = ({ rows }: CheckedTable) =>
  rows.reduce((sum, { cells }) => sum + cells.filter((cell) => cell.doubtful).length, 0)

/** What the person wrote, or confirmed as it is, is no longer in doubt. */
export function withCell(table: CheckedTable, key: number, column: number, text: string): CheckedTable {
  const rows = table.rows.map((row) =>
    row.key === key
      ? { key, cells: row.cells.map((cell, n) => (n === column ? { text, doubtful: false } : cell)) }
      : row,
  )
  return { ...table, rows }
}

export function withRow(table: CheckedTable): CheckedTable {
  const key = Math.max(-1, ...table.rows.map((row) => row.key)) + 1
  const cells = table.columns.map(() => ({ text: '', doubtful: false }))
  return { ...table, rows: [...table.rows, { key, cells }] }
}

const quoted = (text: string) => `"${text.replaceAll('"', '""')}"`

/** A CSV like those of a spreadsheet in French, under the name of the photo. */
export function csvOf(table: CheckedTable, photo: string): File {
  const lines = [table.columns, ...table.rows.map(({ cells }) => cells.map(({ text }) => text))]
  const kept = lines.filter((line) => line.some((text) => text.trim() !== ''))
  const content = kept.map((line) => line.map(quoted).join(';')).join('\r\n')
  return new File([content, '\r\n'], photo.replace(/\.[^.]*$/, '.csv'), { type: 'text/csv' })
}
