import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { AttachmentLevel } from './AttachmentLevel'

it('deux niveaux, aucun choisi d’avance ; en choisir un suffit, au clavier (FR-9 ; spec 047, FR-12)', async () => {
  const onChoose = vi.fn()
  const { rerender } = render(
    <AttachmentLevel name="Offre.pdf" level={null} onChoose={onChoose} disabled={false} />,
  )
  expect(screen.getByRole('group', { name: 'Joindre Offre.pdf comme' })).toBeVisible()
  const buttons = screen.getAllByRole('button')
  expect(buttons.map((b) => [b.textContent, b.getAttribute('aria-pressed')])).toEqual([
    ['Standard', 'false'],
    ['Confidentiel', 'false'],
  ])
  expect(buttons[1]).toHaveAccessibleDescription(
    'Confidentiel : ce fichier ne sera lu que par les modèles que votre organisation permet pour les documents confidentiels.',
  )
  await userEvent.tab()
  await userEvent.keyboard(' ')
  expect(onChoose).toHaveBeenLastCalledWith('standard')
  await userEvent.click(buttons[1])
  expect(onChoose).toHaveBeenLastCalledWith('confidential')

  rerender(<AttachmentLevel name="Offre.pdf" level="standard" onChoose={onChoose} disabled />)
  await userEvent.click(screen.getByRole('button', { name: 'Confidentiel' }))
  expect(onChoose).toHaveBeenCalledTimes(2)
})
