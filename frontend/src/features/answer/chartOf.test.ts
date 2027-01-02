import { describe, expect, it } from 'vitest'
import type { AnswerBlock, ChartBlock } from '../../lib/api'
import { type ChartOf, chartOf } from './chartOf'
import { blockFor, tableOf } from './charts/blockFor'
import type { TableBlock } from './readAnswer'

const LEASES = tableOf(
  [
    '| Bail | Loyer | Écart | Durée |',
    '|---|---|---|---|',
    '| **Nord** | 1 200 € [1] | 5 € | 12 mois |',
    '| Sud | 950,50 € [2] | 6 € | – |',
    '| Est | non trouvé | 7 € | 36 mois [3] |',
    '| Total | 2 150,50 € | | |',
  ].join('\n'),
)
const VALID = blockFor(LEASES, {
  charts: [
    { views: ['bars'], columns: [1], sources: [1, 2] },
    { views: ['bars'], columns: [3], sources: [3] },
  ],
  leftOut: [3],
  notFound: [2],
})
const DATED = tableOf('| Mois | Montant |\n|---|---|\n| 01/2025 | 10 € [1] |\n| 03/2025 | 12 € [1] |')
const CURVE = blockFor(DATED, {
  charts: [{ views: ['curve', 'bars', 'indicators'], columns: [1] }],
  days: ['2025-01-01', '2025-03-01'],
})

/** `block` with a part changed, whatever its type: it comes from outside. */
function changed(block: ChartBlock, change: (copy: ChartBlock) => void): ChartBlock {
  const copy = structuredClone(block)
  change(copy)
  return copy
}

/** A table of `rows` rows, each with `columns` columns of numbers. */
function large(rows: number, columns: number, name = 'Bail') {
  const row = (first: string, cell: string) => `| ${first} |${` ${cell} |`.repeat(columns)}`
  const names = Array.from({ length: rows }, (_, i) => row(i === 0 ? name : `Bail ${i}`, '5 € [1]'))
  return tableOf([row('Nom', 'Loyer'), row('---', '---'), ...names].join('\n'))
}

function read(result: ChartOf) {
  if (result.state === 'invalid') throw new Error('Invalid')
  return result
}

describe('chartOf', () => {
  it('un bloc d’accord avec son tableau : noms du tableau, valeurs du serveur', () => {
    const { drawing, notFound, tooLarge } = read(chartOf(LEASES, VALID))

    expect([...drawing.rows].map(([row, { name }]) => [row, name])).toEqual([
      [0, 'Nord'],
      [1, 'Sud'],
      [2, 'Est'],
    ])
    expect(drawing.label).toBe('Bail')
    expect(drawing.leftOut).toEqual(['Total'])
    expect(drawing.charts.map(({ series }) => series.map(({ name, sources }) => [name, sources]))).toEqual([
      [['Loyer', [1, 2]]],
      [['Durée', [3]]],
    ])
    expect([...drawing.charts[0].series[0].values]).toEqual([
      [0, { text: '1 200 €', value: 1200 }],
      [1, { text: '950,50 €', value: 950.5 }],
    ])
    expect([notFound, tooLarge]).toEqual([['Écart'], false])
    const [january, march] = [...read(chartOf(DATED, CURVE)).drawing.rows.values()]
    expect(Number(march.day) - Number(january.day)).toBe(59)

    // Nothing but a sentence.
    const refused = read(chartOf(LEASES, blockFor(LEASES, { notFound: [1, 3] })))
    expect([refused.drawing.charts, refused.notFound]).toEqual([[], ['Loyer', 'Durée']])
  })

  it.each<[string, AnswerBlock, table?: TableBlock]>([
    ['bloc mal formé', { state: 'invalid', line: 1 }],
    ['identifiant d’un autre tableau', changed(VALID, (b) => (b.id = 'table-9'))],
    ['prêt sans rien à dessiner', changed(VALID, (b) => (b.charts = []))],
    ['impossible avec un dessin', changed(VALID, (b) => (b.state = 'impossible'))],
    ['rien à dire', { ...blockFor(LEASES, {}) }],
    ['une ligne de moins', changed(VALID, (b) => (b.rows = 3))],
    ['une colonne de plus', changed(VALID, (b) => (b.columns = 5))],
    ['ligne de total hors du tableau', changed(VALID, (b) => (b.left_out = [3, 4]))],
    ['colonne refusée hors du tableau', changed(VALID, (b) => (b.not_found = [4]))],
    ['colonne des noms refusée', changed(VALID, (b) => (b.not_found = [0]))],
    ['colonne dessinée et refusée', changed(VALID, (b) => (b.not_found = [1]))],
    ['colonne des noms dessinée', changed(VALID, (b) => (b.charts[0].columns[0].column = 0))],
    ['colonne dessinée hors du tableau', changed(VALID, (b) => (b.charts[1].columns[0].column = 4))],
    ['colonne dessinée deux fois', changed(VALID, (b) => (b.charts[1] = b.charts[0]))],
    ['aucune vue', changed(VALID, (b) => (b.charts[0].views = []))],
    ['deux fois la même vue', changed(VALID, (b) => (b.charts[0].views = ['bars', 'bars']))],
    ['aucune colonne', changed(VALID, (b) => (b.charts[0].columns = []))],
    ['aucune source', changed(VALID, (b) => (b.charts[0].columns[0].sources = []))],
    ['source absente du tableau', changed(VALID, (b) => (b.charts[0].columns[0].sources = [1, 9]))],
    ['ligne oubliée', changed(VALID, (b) => b.charts[0].columns[0].cells.pop())],
    ['lignes dans un autre ordre', changed(VALID, (b) => b.charts[0].columns[0].cells.reverse())],
    ['aucun nombre', changed(VALID, (b) => b.charts[0].columns[0].cells.forEach((c) => (c.text = c.value = null)))],
    ['courbe sans dates', changed(CURVE, (b) => (b.days = null)), DATED],
    ['dates sans courbe', changed(CURVE, (b) => (b.charts[0].views = ['bars'])), DATED],
    ['date oubliée', changed(CURVE, (b) => b.days?.pop()), DATED],
    ['deux fois la même date', changed(CURVE, (b) => b.days?.forEach((d) => (d.day = '2025-01-01'))), DATED],
    ['indicateurs de quatre colonnes', changed(VALID, (b) => (b.charts[0].views = ['indicators']))],
    [
      'sept indicateurs',
      blockFor(large(7, 1), { charts: [{ views: ['indicators'], columns: [1] }] }),
      large(7, 1),
    ],
    // The guard of the plan: whatever the server says, a number drawn is written in the cell shown.
    ['autre nombre que la case', changed(VALID, (b) => (b.charts[0].columns[0].cells[0].text = '1 300 €'))],
    ['même nombre écrit autrement', changed(VALID, (b) => (b.charts[0].columns[0].cells[0].text = '1200 €'))],
    ['valeur dite absente, case remplie', changed(VALID, (b) => Object.assign(b.charts[0].columns[0].cells[0], { text: null, value: null }))],
    ['nombre dans une case qui n’en a pas', changed(VALID, (b) => Object.assign(b.charts[0].columns[0].cells[2], { text: '5 €', value: '5' }))],
    ['autre date que la case', changed(CURVE, (b) => b.days?.forEach((d) => (d.text = '01/2025'))), DATED],
  ])('contenu invalide : %s', (_case, block, table = LEASES) => {
    expect(chartOf(table, block)).toEqual({ state: 'invalid' })
  })

  it('les limites du serveur, contrôlées de nouveau', () => {
    const bars = (rows: number, columns: number[], width = columns.length, name?: string) => {
      const table = large(rows, width, name)
      const { drawing, tooLarge } = read(
        chartOf(table, blockFor(table, { charts: [{ views: ['bars'], columns }] })),
      )
      return [drawing.charts.length, tooLarge]
    }
    const [drawn, refused] = [[1, false], [0, true]]
    expect(bars(30, [1, 2, 3, 4])).toEqual(drawn)
    expect(bars(31, [1])).toEqual(refused)
    expect(bars(2, [1, 2, 3, 4, 5])).toEqual(refused)
    expect(bars(2, [1], 19)).toEqual(drawn)
    expect(bars(2, [1], 20)).toEqual(refused)
    // Counted as the server does: an emoji is one sign.
    expect(bars(2, [1], 1, '🏠'.repeat(200))).toEqual(drawn)
    expect(bars(2, [1], 1, 'é'.repeat(201))).toEqual(refused)

    // Too many series: the other units stay.
    const table = large(2, 6)
    const block = blockFor(table, {
      charts: [
        { views: ['bars'], columns: [1, 2, 3, 4, 5] },
        { views: ['bars'], columns: [6] },
      ],
    })
    const { drawing, tooLarge } = read(chartOf(table, block))
    expect(drawing.charts.map(({ series }) => series.map(({ column }) => column))).toEqual([[6]])
    expect(tooLarge).toBe(true)
  })

  it('un caractère caché est montré, un nom absent est remplacé', () => {
    const table = tableOf('| | a\u202Eb |\n|---|---|\n| Nord\u200B | 5\u200B € [1] |\n| | 6 € |')
    const { drawing } = read(chartOf(table, blockFor(table, { charts: [{ views: ['bars'], columns: [1] }] })))
    expect([...drawing.rows.values()].map(({ name }) => name)).toEqual(['NordU+200B', 'Ligne 2'])
    expect(drawing.label).toBe('')
    expect(drawing.charts[0].series[0].name).toBe('aU+202Eb')
    expect(drawing.charts[0].series[0].values.get(0)?.text).toBe('5U+200B €')
  })

  it('un long nombre se lit par groupes de trois chiffres', () => {
    const table = tableOf('| Ville | Habitants |\n|---|---|\n| Dakar | 1030000 [1] |\n| Saly | 2026 [1] |')
    const { drawing } = read(chartOf(table, blockFor(table, { charts: [{ views: ['bars'], columns: [1] }] })))
    const [{ values }] = drawing.charts[0].series
    expect([...values.values()].map(({ text }) => text)).toEqual(['1\u202f030\u202f000', '2026'])
  })
})
