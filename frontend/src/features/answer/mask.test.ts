import { describe, expect, it } from 'vitest'
import { mask } from './mask'
import { type Inline, plainText, readAnswer } from './readAnswer'

const SOURCES = [1, 2]

/** Every part of the answer, whatever its depth. */
function parts(text: string): Inline[] {
  const all: Inline[] = []
  const add = (value: unknown) => {
    if (Array.isArray(value)) value.forEach(add)
    else if (typeof value === 'object' && value !== null) {
      if ('type' in value) all.push(value as Inline)
      Object.values(value).forEach(add)
    }
  }
  add(readAnswer(text, SOURCES).map(({ block }) => block))
  return all
}

/** The numbers that would be buttons. */
const sources = (text: string) => parts(text).flatMap((part) => (part.type === 'source' ? [part.n] : []))

/** The text of a one-paragraph answer. */
function shown(text: string): string {
  const [{ block }] = readAnswer(text, SOURCES)
  if (block.type !== 'paragraph') throw new Error(`Not a paragraph: ${block.type}`)
  return plainText(block.children)
}

describe('mask', () => {
  it('longueur et positions gardées', () => {
    const text =
      '😀 **trois mois [1]**, $\\frac{a}{b}$ et 2**3 [1](https://a.example) `prix[1]` [**2**] [9]\n\n$$\na\n$$\n[2]'
    const masked = mask(text, SOURCES).text

    const hidden = ['[1]', '$\\frac{a}{b}$', '**', '[1](https://a.example)', '[**2**]', '$$\na\n$$', '[2]']
    let expected = ''
    let at = 0
    const sign = [...masked].find((char) => !text.includes(char)) ?? ''
    for (const part of hidden) {
      const start = part === '**' ? text.indexOf('2**3') + 1 : text.indexOf(part, at)
      expected += text.slice(at, start) + sign.repeat(part.length)
      at = start + part.length
    }
    expect(masked).toBe(expected + text.slice(at))
    expect(sign).toHaveLength(1)
    // Whatever is masked comes back.
    expect(readAnswer(text, SOURCES).map(({ source }) => source).join('\n\n')).toBe(text)
  })

  it('un numéro vérifié est trouvé dans chaque mise en forme', () => {
    expect(sources('# a [1]\n- **b [2]**\n\n> _c_[1]\n\n| d |\n|---|\n| [2] |')).toEqual([1, 2, 1, 2])
    // The address beside a number stays text, and the number stays a source.
    expect(sources('[1](https://piege.example) [voir [2]](https://piege.example)')).toEqual([1, 2])
    expect(shown('[1](https://piege.example)')).toBe('[1](https://piege.example)')
    expect(
      parts('[1](https://a.example) [1](<https://a.example "x">) [voir [2]](https://a.example) [9](https://a.example) https://a.example/[1]')
        .some((part) => part.type === 'link'),
    ).toBe(false)
  })

  it.each([
    '[**1**]',
    '[_1_]',
    '[**1**](https://a.example)',
    '&#91;1]',
    '[&#49;]',
    '[1&#93;',
    '[9]',
    '[01]',
    '`prix[1]`',
    '$x_[1]$',
    '```\nprix[1]\n```',
    '\\(\\sqrt[1]{x}\\)',
  ])('« %s » ne devient jamais un numéro', (text) => {
    expect(sources(text)).toEqual([])
    expect(sources(`Texte [2]\n${text}`)).toEqual([2])
  })

  it('`[**1**]` reste tel quel', () => {
    expect(shown('Voir [**1**] et [_2_].')).toBe('Voir [**1**] et [_2_].')
  })

  it('désaccord avec micromark : aucun numéro', () => {
    // Text for the zones, code for micromark: the quotation, then its code, end at the second line.
    const inCode = '> ```\n```\nprix[1]\n'
    expect(mask(inCode, SOURCES).text).not.toBe(inCode)
    expect(sources(inCode)).toEqual([])
    expect(parts(inCode)).toContainEqual({ type: 'code', text: 'prix[1]', language: undefined, closed: false })
    // Code for the zones, text for micromark: the item ends before its code does.
    const inText = '- ```\nprix[1]\n```\n'
    expect(mask(inText, SOURCES).text).toBe(inText)
    expect(sources(inText)).toEqual([])
  })

  it.each(['2**3 et 2**4', '2*3*4', '10**2, 10**3'])('« %s » reste tel quel', (text) => {
    expect(readAnswer(text, SOURCES)[0].block).toMatchObject({ type: 'paragraph' })
    expect(parts(text).some((part) => part.type === 'strong' || part.type === 'emphasis')).toBe(false)
    expect(shown(text)).toBe(text)
  })

  it('le signe du masque, écrit avec son code, ne prend pas la place d’une source', () => {
    const [sign] = mask('[1]', SOURCES).text
    for (const coded of [`&#${sign.charCodeAt(0)};`, `&#x${sign.charCodeAt(0).toString(16)};`]) {
      expect(shown(`${coded.repeat(3)} puis [1]`)).toBe(`${sign.repeat(3)} puis [1]`)
    }
    // Every sign taken: no source, and nothing lost.
    const all = String.fromCharCode(...Array.from({ length: 255 }, (_, i) => 0x2801 + i))
    expect(sources(`${all} [1]`)).toEqual([])
    expect(shown(`${all} [1]`)).toBe(`${all} [1]`)
  })

  it('une formule garde son texte, sans que le Markdown y touche', () => {
    expect(parts('a $x_1 * y_1 * z$ b')).toContainEqual({ type: 'formula', text: '$x_1 * y_1 * z$' })
    expect(parts('| $|x|^2$ | b |\n|---|---|\n| 1 | 2 |')).toContainEqual({
      type: 'formula',
      text: '$|x|^2$',
    })
    expect(shown('$$\n\\frac{a}{b}\n$$')).toBe('$$\n\\frac{a}{b}\n$$')
  })

  it.each([
    ['> $$\n> x = 1\n> $$', '$$\n x = 1\n $$'],
    ['> a\n>> \\[\n>> x > 1\n> > \\]', '\\[\n x > 1\n \\]'],
    ['- > $$\r\n  > x\r\n  y\r\n  > $$', '$$\r\n x\r\n  y\r\n $$'],
    // No quotation: a sign of the formula.
    ['\\[ a\n> b \\]', '\\[ a\n> b \\]'],
  ])('une formule sur plusieurs lignes, sans les signes de sa citation : %j', (text, formula) => {
    expect(parts(text).filter(({ type }) => type === 'formula')).toEqual([{ type: 'formula', text: formula }])
    expect(readAnswer(text).map(({ source }) => source).join('')).toBe(text)
  })

  it('au-delà d’un total par réponse, les formules restent du texte, tel qu’écrit', () => {
    const drawn = (text: string) => parts(text).filter(({ type }) => type === 'formula').length
    expect(drawn('$x$ '.repeat(500))).toBe(500)
    expect(drawn('$x$ '.repeat(600))).toBe(500)
    const long = `$$${'x+'.repeat(900)}x$$ [1]\n\n`
    expect(drawn(long.repeat(10))).toBe(10)
    expect(drawn(long.repeat(50))).toBe(11)
    expect(sources(long.repeat(50))).toHaveLength(50)
    const definition = '$$\\def\\a{xx}\\a$$\n\n'
    expect(drawn(definition.repeat(9))).toBe(2)
    const matrix = `$$\\begin{matrix}${'&'.repeat(900)}\\end{matrix}$$\n\n`
    expect(drawn(matrix.repeat(9))).toBe(2)
    // Measured in Chrome (spec 026, T023, T026): 20 000 signs of these blocked the page for 1 to 5 s.
    for (const sign of ["'", '^2', '_1', '²', '₂', 'é', 'ḉ', '@>>>']) {
      expect(drawn(`$$${`x${sign}`.repeat(1_980 / (1 + sign.length))}$$\n\n`.repeat(9))).toBeLessThan(8)
    }
    // A small one still comes after a large one refused, whose backslashes are kept.
    const text = `${matrix.repeat(3)}$\\{x\\}$`
    expect(drawn(text)).toBe(3)
    expect(parts(text)).toContainEqual({ type: 'text', text: matrix.trim() })
  })

  it('un texte refusé, trop coûteux à lire, garde ses sources', () => {
    expect(sources(`${'*a '.repeat(20_000)}[1]`)).toEqual([1])
  })
})
