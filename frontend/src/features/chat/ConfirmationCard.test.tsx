import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { ConfirmationEvent } from '../../lib/api'
import { ConfirmationCard } from './ConfirmationCard'

const confirmation: ConfirmationEvent = {
  confirmation_id: 'confirm', server: {name: 'Tickets', host: 'tools.example.com'},
  tool: 'create', description: 'Créer un ticket', expires_at: '2099-01-01T00:00:00Z',
  arguments: [{ name: 'text', value: '<img src="https://evil.example/">' }],
}
it('shows full literal arguments, focuses the request and accepts just one decision', async () => {
  const decide = vi.fn()
  const {container} = render(<ConfirmationCard confirmation={confirmation} onDecide={decide} disabled={false} />)
  expect(screen.getByText('tools.example.com · create')).toBeVisible()
  expect(screen.getByText('Créer un ticket')).not.toBeVisible()
  await userEvent.click(screen.getByText('Ce que dit le service'))
  expect(screen.getByText('Créer un ticket')).toBeVisible()
  expect(screen.getByText(confirmation.arguments[0].value)).toBeVisible()
  expect(container.querySelector('img, a')).toBeNull()
  expect(screen.getByText(/Ce qu'il fera ensuite ne dépend plus de Forge/)).toBeVisible()
  const approve = screen.getByRole('button', {name: 'Autoriser cet appel'})
  await userEvent.dblClick(approve)
  expect(decide).toHaveBeenCalledTimes(1)
  expect(decide).toHaveBeenCalledWith('approve')
})

it('an expired confirmation cannot be submitted', () => {
  const decide = vi.fn()
  render(<ConfirmationCard confirmation={{...confirmation, expires_at: '2000-01-01T00:00:00Z'}} onDecide={decide} disabled={false} />)
  expect(screen.getByRole('status')).toHaveTextContent(/expirée/)
  expect(screen.queryByRole('button', {name:'Autoriser cet appel'})).not.toBeInTheDocument()
  expect(decide).not.toHaveBeenCalled()
})
