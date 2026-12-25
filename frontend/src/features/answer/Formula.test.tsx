import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Formula } from './Formula'
import { readZones } from './zones'

const { raw } = String

/** Each kind of formula of FR-18, and what a screen reader finds in its MathML. */
const KINDS: [string, string, string][] = [
  ['fraction', raw`\(\frac{\pi d^2}{4}\)`, 'mfrac'],
  ['courte', raw`$\sqrt[3]{x}$`, 'mroot'],
  ['matrice', raw`$$A = \begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}$$`, 'mtable'],
  ['intégrale', raw`\[\int_0^1 x^2 \, dx = \frac{1}{3}\]`, 'msubsup'],
  ['dérivée', raw`$$f'(x) = \frac{\partial f}{\partial x}$$`, 'mfrac'],
  ['symboles', raw`$$\Delta H = -286 \ \text{kJ·mol}^{-1}, \lambda \approx 5 \times 10^{-7}$$`, 'mtext'],
  ['suite d’équations', raw`$$\begin{aligned} 2x + 4 &= 10 \\ x &= 3 \end{aligned}$$`, 'mtable'],
  ['sur plusieurs lignes', '$$\nx^2\n$$', 'msup'],
]

const LARGE = 'x'.repeat(900)

/** Formulas that must stay as they are written (FR-20), in place of an effect or of an error. */
const REFUSED: [string, string][] = [
  ['invalide', raw`$$\frac{1}{$$`],
  ['commande inconnue', raw`$$\commandeinconnue{x}$$`],
  ['vide', '$$ $$'],
  ['trop longue', `$$${'x+'.repeat(1_000)}x$$`],
  ['définition sans fin', raw`$$\def\a{\a\a}\a$$`],
  ['définition qui grossit', raw`$$\def\a{${LARGE}}${raw`\a `.repeat(300)}$$`],
  // Few signs to read, many elements to draw: the uses are counted at the price of what they draw.
  ['définition de lettres accentuées', raw`$$\def\a{${'é'.repeat(800)}}${raw`\a `.repeat(11)}$$`],
  ['définition de lettres composées', raw`$$\def\a{${'ḉ'.repeat(800)}}${raw`\a `.repeat(11)}$$`],
  ['définition de primes', raw`$$\def\a{${"x'".repeat(300)}}${raw`\a `.repeat(14)}$$`],
  ['définition à argument', raw`$$\def\a#1{#1#1#1#1#1#1#1#1#1}\a{\a{\a{\a{\a{\a{\a{x}}}}}}}$$`],
  ['définition de cases', raw`$$\def\a{&&&&}\begin{matrix}\a\a\a\end{matrix}$$`],
  ['définition développée', raw`$$\edef\a{xx}${raw`\edef\a{\a\a}`.repeat(30)}\a$$`],
  ['adresse', raw`$$\href{https://piege.example}{x}$$`],
  ['adresse seule', raw`$$\url{https://piege.example}$$`],
  ['adresse déguisée', raw`$$x + \href{javascript&colon;alert(1)}{y}$$`],
  ['adresse cachée', raw`$$x \phantom{\href{https://piege.example}{y}}$$`],
  ['image', raw`$$\includegraphics{https://piege.example/x.png}$$`],
  ['classe', raw`$$\htmlClass{piege}{x}$$`],
  ['identifiant', raw`$$\htmlId{piege}{x}$$`],
  ['style', raw`$$\htmlStyle{position: fixed}{x}$$`],
  ['donnée', raw`$$\htmlData{piege=1}{x}$$`],
  ['fin perdue après %', '$$x_1 = 50 % de y$$'],
  ['console', raw`$$x\message{secret}\errmessage{secret}\show\frac$$`],
  ['sans signes de formule', raw`\frac{1}{2}`],
]

/** A formula that is always drawn: once it is there, the others had their chance. */
const WITNESS = <Formula text="$w$" />

const shown = () => screen.getByTestId('shown')

afterEach(() => vi.restoreAllMocks())

describe('Formula', () => {
  // The first test: KaTeX is loaded once for the file.
  it('telle qu’écrite en attendant, puis d’un coup', async () => {
    const { container } = render(<Formula text="$x^2$" />)

    expect(container.textContent).toBe('$x^2$')
    await screen.findByRole('math')
    expect(container.textContent).not.toContain('$')
  })

  it.each(KINDS)('mise en forme, lisible par un lecteur d’écran : %s', async (_, text, tag) => {
    render(<Formula text={text} />)

    const math = await screen.findByRole('math')
    expect(math.querySelector(tag)).not.toBeNull()
    // The drawing is a second time the same formula: only the MathML is read aloud.
    expect(math.closest('[aria-hidden]')).toBeNull()
    expect(document.querySelector('.katex-html')).toHaveAttribute('aria-hidden', 'true')
    expect(math.closest('[dir]')).toHaveAttribute('dir', 'ltr')
  })

  it('le texte change : la formule aussi', async () => {
    const { container, rerender } = render(<Formula text="$x^2$" />)
    await screen.findByRole('math')

    rerender(<Formula text={raw`$\frac{1}{$`} />)
    expect(container.textContent).toBe(raw`$\frac{1}{$`)
    rerender(<Formula text="$y_1$" />)
    expect(screen.getAllByRole('math')).toHaveLength(1)
    expect(screen.getByRole('math').querySelector('msub')).not.toBeNull()
  })

  it.each(['entre 5 $ et 10 $', '$5 and $10', '5$ ou 10$', 'jamais finie : $$x^2'])(
    'montants, et formule sans fin : du texte (%s)',
    async (text) => {
      expect(readZones(text)).toEqual([])
      render(
        <>
          <p data-testid="shown">
            <Formula text={text} />
          </p>
          {WITNESS}
        </>,
      )

      await screen.findByRole('math')
      expect(shown().textContent).toBe(text)
    },
  )

  it.each(REFUSED)('telle qu’écrite, sans requête : %s', async (_, text) => {
    const logs = (['log', 'info', 'warn', 'error'] as const).map((name) =>
      vi.spyOn(console, name).mockImplementation(() => undefined),
    )
    // An image asks for its address as soon as it has one, even outside the page.
    const image = vi.spyOn(HTMLImageElement.prototype, 'src', 'set')
    render(
      <>
        <p data-testid="shown">
          <Formula text={text} />
        </p>
        {WITNESS}
      </>,
    )

    await screen.findByRole('math')
    expect(shown().textContent).toBe(text)
    expect(shown().querySelector('a, img, svg, .katex, [style], [id]')).toBeNull()
    expect(image).not.toHaveBeenCalled()
    for (const log of logs) expect(log).not.toHaveBeenCalled()
  })

  it('une taille énorme est ramenée à dix fois celle du texte', async () => {
    render(<Formula text={raw`$$\rule{9999em}{9999em}$$`} />)

    await screen.findByRole('math')
    const rule = document.querySelector<HTMLElement>('.katex-html [style*="border"]')
    expect(rule?.style.borderTopWidth).toBe('10em')
    expect(rule?.style.borderRightWidth).toBe('10em')
  })

  it('une formule n’agit pas sur la suivante', async () => {
    render(
      <>
        <Formula text={raw`$$\gdef\prix{b^2}\gdef\frac{x}\prix$$`} />
        <p data-testid="shown">
          <Formula text={raw`$$\prix$$`} />
        </p>
        <Formula text={raw`$$\frac{1}{2}$$`} />
      </>,
    )

    const [first, second] = await screen.findAllByRole('math')
    expect(first.querySelector('msup')).not.toBeNull() // a definition serves its own formula
    expect(shown().textContent).toBe(raw`$$\prix$$`)
    expect(second.querySelector('mfrac')).not.toBeNull()
  })
})
