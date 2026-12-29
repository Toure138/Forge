import { describe, expect, it } from 'vitest'
import { matching, mentionAt, withoutMention } from './mention'

describe('« @ » dans le champ (spec 016, AC-5)', () => {
  it.each([
    ['@', 1, ''],
    ['@juri', 5, 'juri'],
    ['Bonjour @juri suite', 13, 'juri'],
    ['Bonjour\n@juri', 13, 'juri'],
  ])('%j : proposé', (text, caret, query) => {
    expect(mentionAt(text, caret)?.query).toBe(query)
  })

  it.each([
    ['carole@acme.test', 16],
    ['a@b', 3],
    ['@juri suite', 11],
    ['@juri', 0],
    ['@@juri', 6],
    ['', 0],
  ])('%j : rien', (text, caret) => {
    expect(mentionAt(text, caret)).toBeNull()
  })

  it('ni accents, ni majuscules ; le début d’un mot du nom', () => {
    const agents = [{ name: 'Équipe Juridique' }, { name: 'Assistant' }, { name: "Aide d'accueil" }]
    const names = (query: string) => matching(agents, query).map((a) => a.name)
    expect(names('equ')).toEqual(['Équipe Juridique'])
    expect(names('JURI')).toEqual(['Équipe Juridique'])
    expect(names('acc')).toEqual(["Aide d'accueil"])
    expect(names('stant')).toEqual([])
    expect(names('')).toHaveLength(3)
  })

  it('« @… » s’en va, le reste reste', () => {
    const rest = (text: string, caret: number) => withoutMention(text, mentionAt(text, caret)!)
    expect(rest('@juri que dit le contrat', 5)).toBe('que dit le contrat')
    expect(rest('Que dit @juri le contrat', 13)).toBe('Que dit le contrat')
    expect(rest('Que dit @juri', 13)).toBe('Que dit ')
  })
})
