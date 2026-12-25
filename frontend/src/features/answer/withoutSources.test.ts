import { describe, expect, it } from 'vitest'
import { withoutSources } from './withoutSources'

describe('copie sans numéros de source (FR-21, AC-14)', () => {
  it('un tableau garde sa forme, ses titres et ses mots', () => {
    const text = [
      '# Préavis',
      '',
      '| Contrat | Préavis |',
      '|---|---|',
      '| Nord | **Trois mois** [1] |',
      '| Sud | [2] |',
      '',
      '- Pénalités [2]',
      '  - [1] retard',
    ].join('\n')
    expect(withoutSources(text, [1, 2])).toBe(
      [
        '# Préavis',
        '',
        '| Contrat | Préavis |',
        '|---|---|',
        '| Nord | **Trois mois** |',
        '| Sud | |',
        '',
        '- Pénalités',
        '  - retard',
      ].join('\n'),
    )
  })

  it.each([
    ['plusieurs sources de suite', 'Trois mois [1][2]. Puis [2] deux [1].', 'Trois mois. Puis deux.'],
    ['avant une ponctuation', '**Trois mois [1]** ; un an [2] !', '**Trois mois** ; un an !'],
    ['collée au mot suivant', 'Trois [1][2]mois', 'Trois mois'],
    ['à la fin', 'Trois mois [12]', 'Trois mois'],
  ])('%s', (_, text, expected) => {
    expect(withoutSources(text, [1, 2, 12])).toBe(expected)
  })

  it.each([
    'Selon l’article [7] et le tableau [2026].',
    'tab[0] = [x], [ 1 ], [1a], [**1**], [1',
    'Rien entre crochets.',
    '',
  ])('« %s » : ce qui n’est pas une source reste, mot pour mot', (text) => {
    expect(withoutSources(text, [1, 2])).toBe(text)
  })

  it.each([
    ['un code dans une phrase', 'Lire `prix[1]` puis `t[2] `.'],
    ['un bloc de code', '```python\nprix[1] = t[2]\n```'],
    ['un bloc jamais fermé', 'Avant.\n\n```\nprix[1]'],
    ['des formules', String.raw`La racine $\sqrt[1]{x}$, \(\sqrt[2]{y}\) et $$\sqrt[1]{z}$$`],
  ])('ni le code ni les formules ne changent : %s', (_, text) => {
    expect(withoutSources(text, [1, 2])).toBe(text)
    expect(withoutSources(`Trois mois [1].\n\n${text}`, [1, 2])).toBe(`Trois mois.\n\n${text}`)
    // The number that the server puts just after.
    expect(withoutSources('`prix[1]` [1], fin', [1])).toBe('`prix[1]`, fin')
  })

  it('une source et un nombre du texte côte à côte : seule la source part', () => {
    expect(withoutSources('Selon le bon [7] [1], livré [1][7].', [1])).toBe(
      'Selon le bon [7], livré [7].',
    )
    // Without any known source, nothing goes.
    expect(withoutSources('Trois mois [1].', [])).toBe('Trois mois [1].')
  })
})
