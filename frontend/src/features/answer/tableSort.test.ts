import { describe, expect, it } from 'vitest'
import { type TableBlock, readAnswer } from './readAnswer'
import { type SortDirection, sortedRows } from './tableSort'

/** A table of one column, as an answer writes it. */
function rowsOf(cells: readonly string[]): TableBlock['rows'] {
  const [{ block }] = readAnswer(['| a |', '|---|', ...cells.map((cell) => `| ${cell} |`)].join('\n'), [1, 2])
  if (block.type !== 'table') throw new Error('Not a table')
  return block.rows
}

function sorted(cells: readonly string[], direction: SortDirection = 'ascending'): string[] {
  return sortedRows(rowsOf(cells), 0, direction).map((row) => cells[row])
}

/** In order: the sort must find it again from any other. */
const COLUMNS: [name: string, inOrder: string[]][] = [
  ['nombres', ['-12', '−3,5', '0', '0,125', '7', '+8', '1234,5', '12 000']],
  ['montants', ['-5 €', '999 €', '1 234 €', '1\u202f234,50 €', '1.234.567,8 €']],
  ['monnaie devant', ['-$5', '$0.50', '$999', '$1,234.50', '$1,234,567']],
  ['pourcentages', ['-5 %', '0,5 %', '**12 %** [1]', '100 %']],
  ['une unité', ['3 mois', '12 mois', '100 mois']],
  ['dates', ['31/12/2025', '03/04/2026', '02/11/2026']],
  ['dates, année d’abord', ['1999-12-31', '2026-01-02', '2026-11-01']],
  ['textes', ['abricot', 'École', 'épine', '`Zèbre`']],
  // Neither numbers nor dates for all: as texts, the numbers in them by value.
  ['unités différentes', ['3 jours', '3 mois', '12 jours']],
  ['nombre ambigu', ['1,234', '2', '10']],
  ['date qui n’existe pas', ['01/01/2027', '30/02/2026']],
  ['deux formes de dates', ['01/01/2027', '2026-01-01']],
]

describe('sortedRows', () => {
  it.each(COLUMNS)('chaque ligne de FR-17 : %s', (_, inOrder) => {
    const backwards = [...inOrder].reverse()
    expect(sorted(backwards)).toEqual(inOrder)
    expect(sorted(inOrder, 'descending')).toEqual(backwards)
  })

  it('vides et tirets seuls à la fin, dans les deux sens', () => {
    const cells = ['1 234 €', '-', '999 €', '', '— [1]', '–', '[2]', '-5 €']
    const empty = ['-', '', '— [1]', '–', '[2]']
    expect(sorted(cells)).toEqual(['-5 €', '999 €', '1 234 €', ...empty])
    expect(sorted(cells, 'descending')).toEqual(['1 234 €', '999 €', '-5 €', ...empty])
    expect(sorted(empty)).toEqual(empty)
  })

  it('à égalité, l’ordre d’origine dans les deux sens', () => {
    const cells = ['b', '2 €', 'B', '2,0 €', 'é', 'E']
    expect(sorted(['1,0', '2', '1', '2,0'])).toEqual(['1,0', '1', '2', '2,0'])
    expect(sorted(['1,0', '2', '1', '2,0'], 'descending')).toEqual(['2', '2,0', '1,0', '1'])
    expect(sorted(cells.filter((cell) => !cell.includes('€')))).toEqual(['b', 'B', 'é', 'E'])
  })

  it('une ligne plus courte que les autres compte comme vide', () => {
    expect(sortedRows([[], ...rowsOf(['2', '1'])], 0, 'ascending')).toEqual([2, 1, 0])
  })

  it('textes hostiles : bornés, et jamais lus comme des nombres', () => {
    const digits = '1 '.repeat(20_000)
    for (const cell of [digits, '1'.repeat(40_000), `1${' 234'.repeat(10_000)}x`, `${'€'.repeat(40_000)}1`]) {
      const rows = [[[{ type: 'text', text: cell } as const]], ...rowsOf(['2', '10'])]
      const started = performance.now()
      expect(sortedRows(rows, 0, 'ascending')).toHaveLength(3)
      expect(performance.now() - started).toBeLessThan(2_000)
    }
    // A long one makes the column a text: `10` still comes after `2`.
    expect(sorted(['x'.repeat(41), '10', '2'])).toEqual(['2', '10', 'x'.repeat(41)])
  })
})
