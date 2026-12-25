import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { FORMED, expectFormed } from '../../test/answer'
import { SAMPLES } from '../../demo/samples'
import { Answer } from './Answer'
import { CodeBlock } from './CodeBlock'

// The real one, which tells how many times it is worked out.
vi.mock('./CodeBlock', async (original) => {
  const { CodeBlock: real } = await original<typeof import('./CodeBlock')>()
  return { CodeBlock: vi.fn(real) }
})

afterEach(() => vi.restoreAllMocks())

/** Every state of the screen while `text` arrives, one character after the other. */
function* arriving(text: string) {
  const { container, rerender, unmount } = render(<Answer text="" inProgress />)
  for (let i = 1; i <= text.length; i++) {
    const received = text.slice(0, i)
    rerender(<Answer text={received} inProgress />)
    yield { received, container }
  }
  unmount()
}

describe('contenu incomplet (FR-24)', () => {
  it.each([
    ['gras', 'Voir **trois mois**', 'strong', 'trois mois'],
    ['italique', 'Voir *trois mois*', 'em', 'trois mois'],
    ['gras et italique', 'Voir ***trois mois***', 'em > strong', 'trois mois'],
    ['barré', 'Voir ~~trois mois~~', 'del', 'trois mois'],
    ['code dans une phrase', 'Voir `prix[1]`', 'code', 'prix[1]'],
    ['lien', 'Voir [le guide](https://guide.example/a)', 'p > span', 'le guide'],
    // The formula is a component of its own (T015): here, only when it takes its form.
    ['formule', String.raw`Voir $\{ x_1 \\ y_2 \}$`, 'p > span[dir="ltr"]', undefined],
    ['formule entre parenthèses', String.raw`Voir \(\frac{a}{b}\)`, 'p > span[dir="ltr"]', undefined],
    ['formule en bloc', String.raw`$$\begin{aligned} a_1 &= b \\ c \, d \end{aligned}$$`, 'p > span[dir="ltr"]', undefined],
    ['formule entre crochets', String.raw`\[ \{ x \} \]`, 'p > span[dir="ltr"]', undefined],
  ])('%s : le texte tel qu’il est écrit, puis la forme', (_form, text, form, shown) => {
    for (const { received, container } of arriving(text)) {
      const formed = container.querySelector(form)
      if (received !== text) {
        expect(formed, received).toBeNull()
        expect(container.querySelector('strong, em, del, code'), received).toBeNull()
        expect(container.textContent, received).toBe(received.trimEnd())
      } else {
        expect(formed).toBeInTheDocument()
        if (shown !== undefined) expect(formed).toHaveTextContent(shown)
      }
    }
  })

  it('bloc de code : dès son ouverture, puis il grandit', () => {
    const code = 'SELECT 1;\nSELECT 2;'
    for (const { received, container } of arriving(`\`\`\`sql\n${code}`)) {
      const block = container.querySelector('pre')
      const arrived = received.slice('```sql\n'.length).replace(/\n$/, '')
      expect(block?.textContent, received).toBe(received.length < 3 ? undefined : arrived)
    }
  })

  it('bloc de code : sa couleur vient à sa fermeture, sans attendre la fin de la réponse', async () => {
    const closed = '```python\nreturn 1\n```'
    // The first one brings the colours: once they are there, the second one had its chance.
    const { container, rerender } = render(
      <Answer text={`${closed}\n\n\`\`\`python\nreturn 2\n\`\``} inProgress />,
    )
    const colored = () =>
      [...container.querySelectorAll('.text-code-keyword')].map((word) => word.closest('pre')?.textContent)
    await waitFor(() => expect(colored()).toEqual(['return 1']))
    rerender(<Answer text={`${closed}\n\n\`\`\`python\nreturn 2\n\`\`\``} inProgress />)
    await waitFor(() => expect(colored()).toEqual(['return 1', 'return 2']))
  })

  it('formule : dessinée une fois complète, telle qu’écrite avant', async () => {
    const open = String.raw`Voir $x^2$ et \(\frac{a}{b}`
    const { container, rerender } = render(<Answer text={open} inProgress />)
    expect(await screen.findAllByRole('math')).toHaveLength(1)
    expect(container).toHaveTextContent(String.raw`et \(\frac{a}{b}`)
    rerender(<Answer text={`${open}\\)`} inProgress />)
    expect(await screen.findAllByRole('math')).toHaveLength(2)
    expect(container).not.toHaveTextContent('\\(')
  })

  it('tableau : du texte jusqu’à la ligne qui sépare l’en-tête, puis des lignes de plus', () => {
    const header = '| a | b |\n|---|'
    let rows = 0
    for (const { received, container } of arriving(`${header}---|\n| 1 | 2 |\n| 3 | 4 |`)) {
      const table = container.querySelector('table')
      if (received.length <= header.length) {
        expect(table, received).toBeNull()
        expect(container.textContent, received).toBe(received.trimEnd())
        continue
      }
      expect(table, received).toBeInTheDocument()
      const now = container.querySelectorAll('tbody tr').length
      expect(now, received).toBeGreaterThanOrEqual(rows)
      rows = now
    }
    expect(rows).toBe(2)
  })

  it.each(['-5 degrés', '1.5 million'])('« %s » n’est jamais une liste, même un instant', (text) => {
    for (const { received, container } of arriving(text)) {
      expect(container.textContent).toBe(received.trimEnd())
      expect(container.querySelector('li')).toBeNull()
    }
  })

  it.each([
    ['gras', '**début'],
    ['lien', '[début](https://site.example'],
    ['code dans une phrase', '`début'],
    ['formule', '$$\\frac{1}{2'],
    ['formule entre crochets', '\\[ x'],
  ])('%s jamais fermé : la suite garde sa forme', (_form, open) => {
    render(<Answer text={`${open}\n\nLa **suite** et sa \\*fin\\*.`} />)
    expect(screen.getByText('suite').tagName).toBe('STRONG')
    expect(screen.getByText(/et sa \*fin\*\./)).toBeInTheDocument()
  })

  it('un bloc de code jamais fermé va jusqu’à la fin', () => {
    render(<Answer text={'```\ncode\n\n**suite**'} />)
    expect(screen.getByRole('region', { name: 'Code' })).toHaveTextContent('**suite**')
  })
})

/** What a text says, without the signs of its form, nor what a form hides: an address, a language. */
const said = (written: string) =>
  written
    .replace(/^([ \t>]*)(`{3,}|~{3,}).*$/gm, '$1')
    .replace(/(?<!!)\[([^\]\n]*)\]\([^)\n]*\)/g, '$1')
    .replace(/^(?:[ \t>]|[-*+] )*\d+[.)](?=\s|$)/gm, '')
    .replace(/\[[xX]\](?= )/g, '')
    .replace(/<br ?\/?>|&#?\w*;?/gi, '')
    .match(/[\p{L}\p{N}]/gu) ?? []

/** A long code or table is reduced: the rest is one press away. */
function showAll(container: HTMLElement) {
  const more = container.querySelector<HTMLElement>('button[aria-expanded="false"]')
  if (more !== null) fireEvent.click(more)
}

/** The first sign of `signs` that `text` does not hold in this order. */
function missing(signs: readonly string[], text: string): string | undefined {
  let at = 0
  for (const [i, sign] of signs.entries()) {
    at = text.indexOf(sign, at) + sign.length
    if (at < sign.length) return `${signs.slice(Math.max(0, i - 20), i + 1).join('')}…`
  }
  return undefined
}

describe('arrivée du texte (FR-2, FR-24)', () => {
  it.each(SAMPLES.map(({ title, text }) => [title, text]))(
    'petit à petit ou d’un coup, même affichage, rien ne disparaît : %s',
    (_title, text) => {
      const sources = { citationNumbers: [1, 2], onCite: () => undefined }
      const { container, rerender } = render(<Answer text="" {...sources} inProgress />)
      // One sign at a time; a long text repeats the same line, so a few at a time.
      const step = text.length > 600 ? 13 : 1
      for (let end = 1; end < text.length; end += step) {
        const received = text.slice(0, end)
        rerender(<Answer text={received} {...sources} inProgress />)
        showAll(container)
        expect(missing(said(received), container.textContent ?? ''), received).toBeUndefined()
      }
      rerender(<Answer text={text} {...sources} />)
      const whole = render(<Answer text={text} {...sources} />)
      showAll(whole.container)
      expect(whole.container.isEqualNode(container), container.innerHTML).toBe(true)
    },
  )

  it('les blocs finis ne sont pas refaits', () => {
    const start = '# Titre\n\n```sql\nSELECT 1;\n```\n\n'
    const redone = () =>
      vi.mocked(CodeBlock).mock.calls.filter(([{ code }]) => code === 'SELECT 1;').length
    const { rerender } = render(<Answer text={`${start}a`} inProgress />)
    const before = redone()
    const block = screen.getByRole('region', { name: 'Code SQL' })
    for (const more of ['ab', 'ab **c', 'ab **c**\n\n| a |\n|---|\n| 1 |']) {
      rerender(<Answer text={start + more} inProgress />)
    }
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(redone()).toBe(before)
    expect(screen.getByRole('region', { name: 'Code SQL' })).toBe(block)
  })

  it('un bloc dont le sens change avec la suite est refait', () => {
    // The same text, but it is no longer the end of the answer.
    const { container, rerender } = render(<Answer text="**a*" inProgress />)
    expect(container.querySelector('em')).toBeNull()
    rerender(<Answer text={'**a*\n\nb'} inProgress />)
    expect(container.querySelector('em')).toHaveTextContent('a')
  })
})

describe('brouillon (FR-25)', () => {
  it('sans action : ni numéro, ni lien, ni copie, ni export', () => {
    const cite = { citationNumbers: [1], openNumber: 1, onCite: vi.fn() }
    const text = `${FORMED}\n\nUne adresse : https://site.example/a`
    const { container, rerender } = render(<Answer text={text} {...cite} inProgress />)

    expect(screen.getByRole('heading', { name: 'Délais' })).toBeInTheDocument()
    expect(screen.getByText('le guide')).toBeInTheDocument()
    expect(container).toHaveTextContent('Voir le guide [1].')
    expect(screen.getByRole('region', { name: 'Code SQL' })).toHaveTextContent('SELECT 1;')
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()

    rerender(<Answer text={FORMED} {...cite} />)
    expectFormed(container)
  })
})
