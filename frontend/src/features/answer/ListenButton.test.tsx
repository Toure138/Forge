import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ListenButton } from './ListenButton'
import { spokenParts } from './spoken'

const ANSWER = '## Ventes\n\nVous avez vendu **20 000 FCFA** [1].\n\n| Jour | Total |\n| --- | --- |\n| Lundi | 12 500 |\n\n```sql\nSELECT 1\n```'

class Said {
  onend: (() => void) | null = null
  readonly text: string
  constructor(text: string) {
    this.text = text
  }
}

function withVoices(...voices: { lang: string; localService: boolean }[]) {
  const said: Said[] = []
  const cancel = vi.fn()
  vi.stubGlobal('SpeechSynthesisUtterance', Said)
  vi.stubGlobal('speechSynthesis', {
    getVoices: () => voices,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    speak: (one: Said) => said.push(one),
    cancel,
  })
  return { said, cancel }
}

afterEach(() => vi.unstubAllGlobals())

describe('écouter une réponse (spec 050, AC-8)', () => {
  it('sans voix, ou avec une voix à distance ou étrangère : aucun bouton', () => {
    const { unmount } = render(<ListenButton text="Oui." citationNumbers={[]} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    unmount()
    withVoices({ lang: 'fr-FR', localService: false }, { lang: 'en-US', localService: true })
    render(<ListenButton text="Oui." citationNumbers={[]} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('lit les mots seulement, s’arrête à la demande et quand la réponse s’en va', async () => {
    const { said, cancel } = withVoices({ lang: 'fr-FR', localService: true })
    const { unmount } = render(<ListenButton text={ANSWER} citationNumbers={[1]} />)
    await userEvent.click(screen.getByRole('button', { name: 'Écouter' }))
    expect(said.map((one) => one.text)).toEqual([
      'Ventes',
      'Vous avez vendu 20 000 FCFA.',
      'Jour, Total',
      'Lundi, 12 500',
    ])
    act(() => said.at(-1)?.onend?.())
    expect(screen.getByRole('button', { name: 'Écouter' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Écouter' }))
    await userEvent.click(screen.getByRole('button', { name: 'Arrêter la lecture' }))
    await userEvent.click(screen.getByRole('button', { name: 'Écouter' }))
    cancel.mockClear()
    unmount()
    expect(cancel).toHaveBeenCalledOnce()
  })

  it('un texte sans mot ne dit rien', () => {
    expect(spokenParts('```js\n1\n```\n---', [])).toEqual([])
  })
})
