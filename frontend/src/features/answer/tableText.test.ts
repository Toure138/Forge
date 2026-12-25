import { describe, expect, it } from 'vitest'
import { tableAsCsv, tableAsText } from './tableText'

const BOM = '\ufeff'

/** The cells that a spreadsheet makes of a text: quotes undone, one row per line. */
function read(written: string, separator: string): string[][] {
  const rows: string[][] = [[]]
  let cell = ''
  let quoted = false
  for (let i = 0; i < written.length; i++) {
    const char = written[i]
    if (quoted) {
      if (char !== '"') cell += char
      else if (written[i + 1] === '"') cell += written[++i]
      else quoted = false
    } else if (char === '"' && cell === '') {
      quoted = true
    } else if (char === separator || char === '\n') {
      rows[rows.length - 1].push(cell.replace(/\r$/, ''))
      if (char === '\n') rows.push([])
      cell = ''
    } else {
      cell += char
    }
  }
  rows[rows.length - 1].push(cell)
  return rows
}

/** The same rows, as each of the two ways out gives them to a spreadsheet. */
function bothWays(rows: string[][]): string[][][] {
  const csv = tableAsCsv(rows)
  expect(csv.startsWith(BOM)).toBe(true)
  return [read(tableAsText(rows), '\t'), read(csv.slice(BOM.length), ';')]
}

describe('tableText', () => {
  it.each([
    ['égal', '=1+1'],
    ['arobase après une espace', ' @SOMME(A1)'],
    ['plus', '+cmd'],
    ['calcul qui commence par un moins', '-2+3'],
    ['égal après une tabulation', '\t=1+1'],
    ['égal après un retour à la ligne', '\n=1+1'],
    ['égal après une espace insécable', '\u00a0=1+1'],
    ['égal après un caractère sans largeur', '\u200b=1+1'],
    ['égal après une marque de lecture', '\ufeff\u202e =1+1'],
    ['égal pleine largeur', '\uff1d1+1'],
    ['plus pleine largeur', '\uff0bcmd'],
    ['moins pleine largeur', '\uff0d2+3'],
    ['arobase pleine largeur', '\uff20SOMME(A1)'],
    ['petit égal', '\ufe661+1'],
    ['signe moins des mathématiques', '\u22122+3'],
    ['nombre suivi d’un calcul', '-5,2+1'],
    ['nombre, puis une formule à la ligne', '-5\n=1+1'],
    ['programme', "-1|cmd!'A1'"],
    ['égal seul', '='],
  ])('aucune case ne devient une formule : %s', (_case, cell) => {
    for (const rows of bothWays([['A', 'B'], [cell, 'suite']])) {
      // An apostrophe first: a spreadsheet then reads a text. The rest of the cell is intact.
      expect(rows).toEqual([['A', 'B'], [`'${cell}`, 'suite']])
    }
  })

  it.each(['-5,2', '+12', '-5.2', '- 5', '-1 250,50', '-1\u202f250,50', '-12 %', '-12 €', '-$12', '-'])(
    '« %s » reste un nombre, ou un simple tiret',
    (cell) => {
      for (const rows of bothWays([[cell]])) expect(rows).toEqual([[cell]])
    },
  )

  it('une formule entre guillemets reste entre guillemets', () => {
    // Without its own quotes, the pasted cell would lose them, and become a formula.
    for (const rows of bothWays([['"=1+1"']])) expect(rows).toEqual([['"=1+1"']])
  })

  it('accents, arabe, guillemets et lignes : chaque valeur dans sa colonne', () => {
    const table = [
      ['Critère', 'العقد', 'Détail'],
      ['Durée', 'ثلاثة أشهر', 'un ; deux'],
      ['« Préavis »', 'dit "trois mois"', 'ligne 1\nligne 2'],
      ['a\tb', '', '12 %'],
      ['5 = 5', 'a-b', 'x@site.example'],
    ]
    for (const rows of bothWays(table)) expect(rows).toEqual(table)

    expect(tableAsText([['a', 'b'], ['c', 'd']])).toBe('a\tb\nc\td')
    expect(tableAsCsv([['é', 'b;c'], ['d', '']])).toBe(`${BOM}é;"b;c"\r\nd;`)
  })
})
