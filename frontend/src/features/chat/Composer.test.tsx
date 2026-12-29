import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { OPUS_MODEL } from '../../test/fixtures'
import { Composer } from './Composer'

type Props = Parameters<typeof Composer>[0]

const field = () => screen.getByLabelText('Message')
const add = () => screen.getByRole('button', { name: 'Ajouter' })
const panel = () => screen.queryByRole('group', { name: 'Ajouter à la question' })

function show(props: Partial<Props> = {}) {
  const onSend = vi.fn<Props['onSend']>().mockResolvedValue(true)
  const all: Props = { canSend: true, isBusy: false, model: null, conversation: 0, onSend, ...props }
  const view = render(<Composer {...all} />)
  return { onSend, again: (more: Partial<Props>) => view.rerender(<Composer {...all} {...more} />) }
}

describe('le champ de message (spec 016, AC-3)', () => {
  it('Entrée envoie, Maj + Entrée va à la ligne', async () => {
    const { onSend } = show()
    await userEvent.type(field(), 'Un{Shift>}{Enter}{/Shift}Deux')
    expect(field()).toHaveValue('Un\nDeux')
    expect(onSend).not.toHaveBeenCalled()

    await userEvent.type(field(), '{Enter}')
    expect(onSend).toHaveBeenCalledExactlyOnceWith('Un\nDeux', { asTable: false })
    expect(field()).toHaveValue('')
  })

  it('une composition en cours n’envoie pas', () => {
    const { onSend } = show()
    fireEvent.change(field(), { target: { value: 'にほん' } })
    const enter = createEvent.keyDown(field(), { key: 'Enter', isComposing: true })
    fireEvent(field(), enter)
    expect(onSend).not.toHaveBeenCalled()
    expect(enter.defaultPrevented).toBe(false)
  })

  it('ni vide, ni pendant une réponse, ni quand rien ne peut partir', async () => {
    const { onSend, again } = show()
    await userEvent.type(field(), '  {Enter}')
    again({ isBusy: true })
    await userEvent.type(field(), 'Un{Enter}')
    again({ canSend: false })
    await userEvent.type(field(), '{Enter}')
    expect(onSend).not.toHaveBeenCalled()
  })
})

describe('« Ajouter » (spec 016, AC-2)', () => {
  it('sans rien à y mettre, le bouton n’existe pas', () => {
    show()
    expect(screen.queryByRole('button', { name: 'Ajouter' })).toBeNull()
  })

  it('fermé au départ, il montre ce qui est choisi ; Échap le ferme et rend le focus', async () => {
    show({ add: <button type="button">Contrats</button>, chosen: ['Bases : Contrats'], offersTable: true })
    expect(add()).toHaveAttribute('aria-expanded', 'false')
    expect(panel()).toBeNull()
    expect(screen.getByText('Bases : Contrats')).toBeVisible()

    await userEvent.click(add())
    expect(panel()).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Répondre avec un tableau' }))
    await userEvent.keyboard('{Escape}')
    expect(panel()).toBeNull()
    expect(add()).toHaveFocus()
    expect(screen.getByText('Réponse avec un tableau')).toBeVisible()
  })

  it('ouvert pour un agent qui exige un choix ; l’envoi le ferme, un refus le rouvre', async () => {
    const { onSend, again } = show({ add: 'Les bases', needsChoice: true, offersTable: true })
    expect(panel()).toBeVisible()
    await userEvent.type(field(), 'Un{Enter}')
    expect(onSend).toHaveBeenCalledOnce()
    again({ isBusy: true })
    expect(panel()).toBeNull()
    again({ isBusy: false })
    expect(panel()).toBeVisible()

    again({ model: OPUS_MODEL })
    await userEvent.click(add())
    // The bases of a conversation are fixed; a table may still be asked for.
    expect(panel()).not.toHaveTextContent('Les bases')
    expect(screen.getByRole('button', { name: 'Répondre avec un tableau' })).toBeVisible()

    again({ conversation: 1 })
    expect(panel()).toHaveTextContent('Les bases')
  })
})
