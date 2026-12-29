import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import { AttachmentLevel } from './AttachmentLevel'

it('deux niveaux, aucun choisi, la phrase de FR-9, au clavier', async () => {
  const onChange = vi.fn()
  render(<AttachmentLevel name="Offre.pdf" level={null} onChange={onChange} disabled={false} />)
  const group = screen.getByRole('group', { name: 'Niveau de Offre.pdf' })
  expect(group).toHaveAccessibleDescription(
    'Confidentiel : ce fichier ne sera lu que par les modèles que votre organisation permet pour les documents confidentiels.',
  )
  const radios = screen.getAllByRole('radio')
  expect(radios.map((radio) => (radio as HTMLInputElement).checked)).toEqual([false, false])
  await userEvent.tab()
  await userEvent.keyboard(' ')
  expect(onChange).toHaveBeenLastCalledWith('standard')
  await userEvent.click(screen.getByRole('radio', { name: 'Confidentiel' }))
  expect(onChange).toHaveBeenLastCalledWith('confidential')
})
