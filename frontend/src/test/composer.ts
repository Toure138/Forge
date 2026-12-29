import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

/** « Ajouter » (spec 016): opened when it is not yet. */
export async function openAdd() {
  const button = await screen.findByRole('button', { name: 'Ajouter' })
  if (button.getAttribute('aria-expanded') === 'false') await userEvent.click(button)
}
