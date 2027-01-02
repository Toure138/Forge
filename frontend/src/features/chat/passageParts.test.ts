import { expect, it } from 'vitest'
import { passageParts } from './passageParts'

it('sépare les textes et les tableaux d’un passage', () => {
  const text =
    'Ventes\n\n| Ligne | Client |\n| --- | ---: |\n| 2 | Awa \\| Fils |\n| 3 | <b>Koffi</b> |\n\nFin.'
  expect(passageParts(text)).toEqual([
    { text: 'Ventes' },
    { header: ['Ligne', 'Client'], rows: [['2', 'Awa | Fils'], ['3', '<b>Koffi</b>']] },
    { text: 'Fin.' },
  ])
})

it.each(['Un texte\nsur deux lignes.', '| seul |', 'a | b\n--- | ---', ''])(
  'laisse tel quel ce qui n’est pas un tableau : %j',
  (text) => expect(passageParts(text)).toEqual(text === '' ? [] : [{ text }]),
)
