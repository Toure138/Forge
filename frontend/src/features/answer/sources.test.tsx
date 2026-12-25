import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MESSAGE, SOURCE, THREAD } from '../../test/analysis'
import { mockFetch } from '../../test/fetch'
import { Sources } from '../chat/Sources'
import { useCitationViewer } from '../chat/useCitationViewer'
import { Answer } from './Answer'

afterEach(() => vi.restoreAllMocks())

/** An answer whose verified sources are 1 and 2. */
function show(text: string, openNumber?: number) {
  const onCite = vi.fn()
  const { container, unmount } = render(
    <Answer text={text} citationNumbers={[1, 2]} openNumber={openNumber} onCite={onCite} />,
  )
  return { container, onCite, unmount }
}

const NAME = /^Ouvrir la source/
const markers = () =>
  screen.queryAllByRole('button', { name: NAME }).map((button) => button.textContent)

/** The words underlined, in order. */
const underlined = (container: HTMLElement) =>
  [...container.querySelectorAll('[class*="decoration-brand"]')].map((found) => found.textContent).join('')

describe('numéros de source', () => {
  it.each([
    ['un texte', 'Trois mois [1].', 'P'],
    ['un gras', '**Trois mois [1]**.', 'STRONG'],
    ['un titre', '## Préavis [1]', 'H4'],
    ['une liste', '- a\n  - trois mois [1]', 'P'],
    ['une citation', '> trois mois [1]', 'P'],
    ['une case de tableau', '| a | b |\n|---|---|\n| c | trois mois [1] |', 'TD'],
    ['un en-tête de tableau', '| a | mois [1] |\n|---|---|\n| c | d |', 'TH'],
    ['un tableau mal formé', '| a |\n|---|\n| c | trois mois [1] |', 'P'],
  ])('un numéro vérifié dans chaque endroit : %s', async (_place, text, parent) => {
    const { onCite } = show(text)

    const marker = screen.getByRole('button', { name: 'Ouvrir la source 1' })
    expect(marker.closest('p, strong, h4, td, th')?.tagName).toBe(parent)
    // The brackets stay, for whoever copies the text.
    expect(marker).toHaveTextContent('[1]')
    await userEvent.click(marker)
    // The button comes back with the focus when the source closes.
    expect(onCite).toHaveBeenCalledExactlyOnceWith(1, marker)
  })

  it.each([
    ['un code', 'Lire `prix[1]`.', 'Lire prix[1].'],
    ['un bloc de code', '```\nprix[1]\n```', 'prix[1]'],
    ['une formule', 'Soit $x_[1]$.', 'x_[1]'],
    ['un numéro mis en forme', 'Voir [**2**].', 'Voir [**2**].'],
    ['un numéro sans source', 'Voir [9].', 'Voir [9].'],
    ['un numéro écrit avec un code', 'Voir &#91;1].', 'Voir [1].'],
    ['une case à cocher', '- [x] 1', '1'],
  ])('jamais un bouton : %s', (_case, text, shown) => {
    const { container } = show(text)

    expect(markers()).toEqual([])
    expect(container).toHaveTextContent(shown)
  })

  it('le bouton reste le même quand sa source s’ouvre : il reprend le focus à sa fermeture', () => {
    const answer = (openNumber?: number) => (
      <Answer
        text="Un début. Trois mois [1]. Fin."
        citationNumbers={[1]}
        openNumber={openNumber}
        onCite={vi.fn()}
      />
    )
    const { container, rerender } = render(answer())
    const marker = screen.getByRole('button', { name: NAME })
    rerender(answer(1))
    expect(underlined(container)).toBe('Trois mois')
    expect(screen.getByRole('button', { name: NAME })).toBe(marker)
  })

  it('une formule est dessinée partout, aussi dans la phrase d’une source ouverte', async () => {
    const { container } = show('La valeur $x_1$ est nulle [1].\n\n- $x_2$\n\n| a |\n|---|\n| $x_3$ |', 1)
    const drawn = await screen.findAllByRole('math')
    expect(drawn.map((math) => math.closest('p, li p, td')?.tagName)).toEqual(['P', 'P', 'TD'])
    expect(drawn[0].closest('[class*="decoration-brand"]')).not.toBeNull()
    expect(container).not.toHaveTextContent('$')
  })

  it('un bouton existe seulement si la réponse a cette source', () => {
    const { unmount } = show('a [1][2][3]')
    expect(markers()).toEqual(['[1]', '[2]'])
    unmount()

    // Nothing to open them with (a draft, a text to approve): text.
    render(<Answer text="Texte [1]" citationNumbers={[1]} />)
    expect(screen.getByText('Texte [1]')).toBeVisible()
    render(<Answer text="Autre [1]" onCite={() => {}} />)
    expect(screen.getByText('Autre [1]')).toBeVisible()
    expect(markers()).toEqual([])
  })

  it('`[1](https://…)` ouvre la source, jamais le site', async () => {
    const spy = mockFetch({})
    const { container, onCite } = show(
      '[1](https://piege.example/?d=SECRET) [voir [2]](https://piege.example) [9](https://piege.example)',
    )

    // The address is text, beside the number.
    expect(container).toHaveTextContent(
      '[1](https://piege.example/?d=SECRET) [voir [2]](https://piege.example) [9](https://piege.example)',
    )
    const buttons = screen.getAllByRole('button')
    expect(buttons.map((button) => button.textContent)).toEqual(['[1]', '[2]'])
    for (const button of buttons) await userEvent.click(button)
    expect(onCite.mock.calls.map(([n]) => n as number)).toEqual([1, 2])
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(container.querySelector('a')).toBeNull()
    expect(spy).not.toHaveBeenCalled()
  })

  it('une note de bas de page reste du texte', async () => {
    // Spec 026, AC-16.
    const { container } = render(
      <WithSources text={'Trois mois [1], sauf accord[^1].\n\n[^1]: Un accord **écrit**.'} />,
    )
    expect(markers()).toEqual(['[1]'])
    expect([...container.querySelectorAll('p')].map((p) => p.textContent)).toEqual([
      'Trois mois [1], sauf accord[^1].',
      '[^1]: Un accord écrit.',
    ])
    expect(screen.getByText('écrit').tagName).toBe('STRONG')
    await userEvent.click(screen.getByRole('button', { name: 'Sources (1)' }))
    const list = screen.getByRole('region', { name: 'Sources (1)' })
    expect(within(list).getAllByRole('button', { name: /^Source \d/ })).toHaveLength(1)
  })

  it.each([
    ['la dernière phrase seulement', 'Un début. Le préavis est de trois mois [1]. La suite.', 'Le préavis est de trois mois'],
    ['une mise en forme traversée', 'Un **début. Le préavis** est `de` *trois* mois [1]', 'Le préavis est de trois mois'],
    ['deux numéros de suite', 'Trois mois [2][1]. Fin.', 'Trois mois'],
    ['après une autre source', 'Trois mois [2], puis un an [1].', ', puis un an'],
    ['après un retour à la ligne', 'Un<br>Deux [1]', 'Deux'],
    ['une case', '| Un | Deux |\n|---|---|\n| Trois. Quatre | Cinq [1] |', 'Cinq'],
    ['la même source deux fois', '- Un [1]\n- Deux [1]\n- Trois [2]', 'UnDeux'],
    ['rien avant', '[1] Un', ''],
  ])('la phrase avant une source ouverte est soulignée : %s', (_case, text, expected) => {
    const { container, unmount } = show(text, 1)
    expect(underlined(container)).toBe(expected)
    unmount()

    expect(underlined(show(text).container)).toBe('')
  })
})

/** An answer whose only verified source is 1, with its list. */
function WithSources({ text }: { text: string }) {
  const viewer = useCitationViewer('org-acme', THREAD, MESSAGE, ONLY_SOURCE)
  return (
    <>
      <Answer text={text} citationNumbers={[1]} onCite={(n) => viewer.open(n)} />
      <Sources orgId="org-acme" sources={ONLY_SOURCE} viewer={viewer} canDownload />
    </>
  )
}

const ONLY_SOURCE = [SOURCE]
