import { describe, expect, it } from 'vitest'
import { SAMPLES, longAnswer } from '../../demo/samples'
import { growingAnswer } from './growingAnswer'
import { readAnswer } from './readAnswer'

/** What begins, goes on or ends a form, and what looks like it. */
const PIECES = [
  'mot', ' ', '\n', '\n', '\n\n', '\n\n', '\r\n', '\r\n\r\n', '\r', '\n \t\n', '\n\n\n', '  ', '    ', '\t',
  '- ', '-', '* ', '+ ', '1. ', '2) ', '3', '1986. ', '- [ ] ', '- [x] ', '> ', '>', '# ', '### ', '---', '***',
  '**', '*', '_', '~~', '`', '``', '```', '```sql\n', '```\n', '~~~\n', '- ```\n', '> ```\n',
  '| a | b |\n|---|---|\n| 1 | 2 |', '| 3 | 4 |\n', '|', '|---|\n',
  '$', '$$', '$x^2$', '\\[', '\\]', '\\(', '\\)', '\\', '\\*', '\\frac{a}{b}',
  '[1]', '[**1**]', '[1](https://a.example)', '[mot](https://b.example/c)', 'https://d.example', 'www.e.example',
  '[1]: https://f.example', '<br>', '<', '>', '<a title="', '<b', '&#58;', '&amp;', '![x](https://g.example/h.png)',
  '===', '2**3', '\u28ff', '\ufeff', 'é', 'سلام',
]

/** Numbers that look random, the same at each run (mulberry32). */
function random(seed: number): () => number {
  let state = seed
  return () => {
    state = (state + 0x6d2b79f5) | 0
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state)
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32
  }
}

function expectSameAsWhole(text: string, chunk: () => number) {
  const read = growingAnswer()
  for (let end = chunk(); ; end += chunk()) {
    const received = text.slice(0, end)
    expect(read(received), JSON.stringify(received)).toEqual(readAnswer(received))
    if (end >= text.length) return
  }
}

describe('une réponse qui arrive (AC-2, AC-21)', () => {
  it.each(SAMPLES.map(({ title, text }) => [title, text]))(
    'lue par sa fin ou en entier, même lecture : %s',
    (_title, text) => expectSameAsWhole(text, () => (text.length > 600 ? 13 : 1)),
  )

  it('lue par sa fin ou en entier, même lecture : textes au hasard', () => {
    for (let seed = 1; seed <= 100; seed++) {
      const next = random(seed)
      const piece = () => PIECES[Math.floor(next() * PIECES.length)]
      const text = Array.from({ length: 5 + Math.floor(next() * 40) }, piece).join('')
      expectSameAsWhole(text, () => 1 + Math.floor(next() * 8))
    }
  }, 30_000)

  it.each([
    ['une liste qui continue', '- a\n\nb\n\n- c\n\n', '- d'],
    ['une liste numérotée qui continue', 'a\n\n1. b\n\n2', '. c'],
    ['une balise ouverte autour d’une adresse', 'a\n\n<img alt="\n\nVoir https://site.example/a\n\nb', '">'],
    ['un bloc de code ouvert dans une liste', 'a\n\n- ```\n  x\n\nVoir $x^2$', '\n```\n\n$y^2$'],
    ['une formule ouverte', 'a\n\n$$\nx\n\ny', '\n$$'],
  ])('%s', (_case, start, end) => {
    const read = growingAnswer()
    expect(read(start)).toEqual(readAnswer(start))
    expect(read(start + end)).toEqual(readAnswer(start + end))
  })

  it('un autre texte est lu depuis son début', () => {
    const read = growingAnswer()
    read('# Un\n\nDeux\n\nTrois')
    expect(read('# Autre\n\nDeux\n\nTrois')).toEqual(readAnswer('# Autre\n\nDeux\n\nTrois'))
    expect(read('Un')).toEqual(readAnswer('Un'))
  })

  it('ce qui ne peut plus changer n’est pas relu', () => {
    const read = growingAnswer()
    const text = longAnswer(3_000)
    const before = read(text.slice(0, 2_500))
    const after = read(text)
    const kept = after.filter((block, i) => block === before[i]).length
    expect(before.length - kept).toBeLessThanOrEqual(2)
  })
})
