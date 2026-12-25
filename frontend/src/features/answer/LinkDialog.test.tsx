import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../../test/fetch'
import { AnswerLink } from './AnswerLink'
import { safeAddress } from './safeAddress'

/** What the browser would open, and how: the page itself never leaves. */
const followed: HTMLAnchorElement[] = []
const follow = (e: MouseEvent) => {
  const link = (e.target as Element).closest('a')
  if (link === null) return
  e.preventDefault()
  followed.push(link)
}

afterEach(() => {
  vi.restoreAllMocks()
  document.removeEventListener('click', follow, true)
  followed.length = 0
})

function show(address: string, text: string) {
  const safe = safeAddress(address)
  if (safe === undefined) throw new Error(`Refused: ${address}`)
  document.addEventListener('click', follow, true)
  const fetches = mockFetch({})
  const opened = vi.spyOn(window, 'open')
  render(
    <p>
      Voir <AnswerLink address={safe} text={text}>{text}</AnswerLink>, puis la suite.
    </p>,
  )
  return {
    link: screen.getByRole('button', { name: text }),
    nothingOpened: () => {
      expect(fetches).not.toHaveBeenCalled()
      expect(opened).not.toHaveBeenCalled()
      expect(followed).toEqual([])
      // Neither a preview, nor an icon of the site.
      expect(document.querySelector('img, iframe, link, script')).toBeNull()
    },
  }
}

const dialog = () => screen.getByRole('alertdialog', { name: 'Ouvrir ce lien ?' })

// A Cyrillic « а » in the name, and a secret behind the page.
const TRAP = 'http://b\u0430nque.example/page?d=SECRET'

describe('LinkDialog', () => {
  it('adresse entière, forme sans ambiguïté et avertissements', async () => {
    const { link, nothingOpened } = show(TRAP, 'site-connu.example')
    // In the answer, no `<a>`: a middle click or a drag would open it without asking.
    expect(document.querySelector('a')).toBeNull()

    await userEvent.click(link)
    const box = dialog()
    const address = within(box).getByRole('region', { name: 'Adresse entière' })
    expect(address.textContent).toBe(TRAP)
    expect(address).toHaveAttribute('dir', 'ltr')
    // The name of the site stands out, inside the address and alone above it.
    expect(address.querySelector('strong')?.textContent).toBe('b\u0430nque.example')
    expect(within(box).getByText('xn--bnque-4ve.example')).toBeVisible()
    expect(within(box).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      expect.stringMatching(/texte du lien ressemble à une autre adresse/),
      expect.stringMatching(/peuvent en imiter d'autres.*xn--bnque-4ve\.example/),
      expect.stringMatching(/informations après le nom de la page/),
      expect.stringMatching(/pas chiffrée/),
    ])
    nothingOpened()
  })

  it('un lien ordinaire n’a aucun avertissement', async () => {
    const { link } = show('https://site.example/page', 'la page')
    await userEvent.click(link)

    expect(within(dialog()).queryByRole('list')).not.toBeInTheDocument()
  })

  it('annuler et Échap ne chargent rien et rendent le focus', async () => {
    const user = userEvent.setup()
    const { link, nothingOpened } = show('https://site.example/page', 'la page')
    const ways = [
      () => user.click(within(dialog()).getByRole('button', { name: 'Annuler' })),
      () => user.keyboard('{Escape}'),
      () => user.keyboard('{Enter}'), // « Annuler » has the focus first
    ]
    for (const leave of ways) {
      link.focus()
      await user.keyboard('{Enter}')
      expect(within(dialog()).getByRole('button', { name: 'Annuler' })).toHaveFocus()
      await leave()
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      expect(link).toHaveFocus()
    }
    nothingOpened()
  })

  it('Tab reste dans la fenêtre, dans les deux sens', async () => {
    const user = userEvent.setup()
    const { link } = show('https://site.example/page', 'la page')
    await user.click(link)

    const box = dialog()
    const stops = [
      within(box).getByRole('button', { name: 'Annuler' }),
      within(box).getByRole('button', { name: "Copier l'adresse" }),
      within(box).getByRole('link', { name: /^Ouvrir/ }),
      within(box).getByRole('region', { name: 'Adresse entière' }),
    ]
    for (const stop of [...stops, stops[0]]) {
      expect(stop).toHaveFocus()
      await user.tab()
    }
    await user.tab({ shift: true })
    for (const stop of [stops[0], stops[3], stops[2]]) {
      expect(stop).toHaveFocus()
      await user.tab({ shift: true })
    }
  })

  it('copier : l’adresse exacte, sans l’ouvrir', async () => {
    const user = userEvent.setup()
    const { link, nothingOpened } = show(TRAP, 'le site')
    await user.click(link)
    await user.click(screen.getByRole('button', { name: "Copier l'adresse" }))

    expect(await navigator.clipboard.readText()).toBe(TRAP)
    expect(dialog()).toBeVisible()
    nothingOpened()
  })

  it('ouvrir : adresse exacte, sans provenance, et redemandé à chaque fois', async () => {
    const user = userEvent.setup()
    const { link } = show(TRAP, 'le site')
    for (const time of [1, 2]) {
      await user.click(link)
      expect(followed).toHaveLength(time - 1)
      await user.click(within(dialog()).getByRole('link', { name: 'Ouvrir dans un nouvel onglet' }))

      expect(followed).toHaveLength(time)
      const target = followed[time - 1]
      expect(target).toHaveAttribute('href', TRAP)
      expect(target).toHaveAttribute('target', '_blank')
      expect(target.relList).toContain('noopener')
      expect(target.relList).toContain('noreferrer')
      expect(target).toHaveAttribute('referrerpolicy', 'no-referrer')
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
      expect(link).toHaveFocus()
    }
  })
})
