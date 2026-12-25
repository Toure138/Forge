import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AnswerCopy } from './AnswerCopy'

const TEXT = String.raw`**Trois mois** [1], \(\sqrt[1]{x}\) et ` + '`prix[1]` [2].'

afterEach(() => vi.restoreAllMocks())

describe('AnswerCopy (FR-31, AC-13)', () => {
  it('avec ou sans les numéros : le texte tel que le modèle l’a écrit', async () => {
    const user = userEvent.setup() // gives the page a clipboard
    render(<AnswerCopy text={TEXT} citationNumbers={[1, 2]} />)
    await user.click(screen.getByRole('button', { name: 'Copier avec les numéros' }))
    expect(await navigator.clipboard.readText()).toBe(TEXT)
    await user.click(screen.getByRole('button', { name: 'Copier sans les numéros' }))
    expect(await navigator.clipboard.readText()).toBe(
      String.raw`**Trois mois**, \(\sqrt[1]{x}\) et ` + '`prix[1]`.',
    )
  })

  it('sans source : un seul bouton', async () => {
    const user = userEvent.setup()
    render(<AnswerCopy text={TEXT} />)
    expect(screen.getAllByRole('button')).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Copier la réponse' }))
    expect(await navigator.clipboard.readText()).toBe(TEXT)
  })
})
