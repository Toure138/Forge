import { describe, expect, it } from 'vitest'
import { daysOf, requestOf, requestWords, startOf } from './requests'

const COLUMNS = [
  { name: 'le', kind: 'date' },
  { name: 'montant', kind: 'number' },
  { name: 'etat', kind: 'text' },
] as const

describe('la demande faite des choix (spec 052)', () => {
  it('les périodes ont leurs deux jours compris, la semaine commence lundi (AC-8)', () => {
    const at = (day: string) => new Date(`${day}T12:00:00`)
    expect(daysOf('week', at('2026-12-31'))).toEqual(['2026-12-28', '2027-01-03'])
    expect(daysOf('week', at('2027-01-03'))).toEqual(['2026-12-28', '2027-01-03']) // a Sunday
    expect(daysOf('week', at('2026-12-28'))).toEqual(['2026-12-28', '2027-01-03']) // a Monday
    expect(daysOf('month', at('2028-02-10'))).toEqual(['2028-02-01', '2028-02-29'])
    expect(daysOf('last_month', at('2026-01-31'))).toEqual(['2025-12-01', '2025-12-31'])
    expect(daysOf('year', at('2026-06-15'))).toEqual(['2026-01-01', '2026-12-31'])
    expect(daysOf('today', at('2026-06-05'))).toEqual(['2026-06-05', '2026-06-05'])
  })

  it('le résumé ne propose pas le total d’un numéro', () => {
    const number = (name: string) => ({ name, kind: 'number' as const })
    expect(startOf([number('numero'), number('client_id'), number('Montant')]).measures).toEqual([
      { key: 0, does: 'sum', column: 'Montant' },
    ])
    expect(startOf([number('id')]).measures).toEqual([])
  })

  it('les filtres et le résumé, puis les mêmes en mots', () => {
    const start = startOf(COLUMNS)
    expect(requestOf('t', start, new Date())).toMatchObject({ filters: [], summary: null })
    const request = requestOf(
      't',
      {
        ...start,
        period: 'week',
        filters: [
          { key: 1, column: 'etat', test: 'equal', value: 'confirmée' },
          { key: 2, column: 'montant', test: 'empty', value: 'oublié' },
        ],
        isSummary: true,
        by: 'etat',
      },
      new Date('2026-12-31T12:00:00'),
    )
    expect(request.filters).toEqual([
      { column: 'le', test: 'at_least', values: ['2026-12-28'] },
      { column: 'le', test: 'at_most', values: ['2027-01-03'] },
      { column: 'etat', test: 'equal', values: ['confirmée'] },
      { column: 'montant', test: 'empty', values: [] },
    ])
    expect(request.summary).toEqual({
      by: [{ column: 'etat', each: 'value' }],
      measures: [{ does: 'sum', column: 'montant' }],
    })
    expect(requestWords(request)).toEqual([
      'le : du 28 décembre 2026 au 3 janvier 2027',
      'etat : confirmée',
      'montant : est vide',
      'Résumé : Total de montant, nombre de lignes, par etat',
    ])
  })
})
