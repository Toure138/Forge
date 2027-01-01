import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { ToolServerChoice } from '../../lib/api'
import { ToolServerPicker } from './ToolServerPicker'

const server: ToolServerChoice = {
  id: 'tickets', name: 'Suivi des tickets', host: 'tools.example.com',
  level: 'confidential',
  connection: null,
  tools: [{ name: 'search', description: 'Recherche', kind: 'read' },
    { name: 'create', description: 'Création', kind: 'action' }],
}

it('announces the server, tools, data destination and confirmation', async () => {
  const select = vi.fn()
  const { rerender } = render(<ToolServerPicker orgId="acme" onConnected={vi.fn()} servers={[server]} selected={null} onSelect={select} disabled={false} />)
  expect(screen.getByLabelText('Application')).toHaveValue('')
  await userEvent.selectOptions(screen.getByLabelText('Application'), 'tickets')
  expect(select).toHaveBeenCalledWith('tickets')
  rerender(<ToolServerPicker orgId="acme" onConnected={vi.fn()} servers={[server]} selected={server} onSelect={select} disabled />)
  expect(screen.getByLabelText('Application')).toBeDisabled()
  await userEvent.click(screen.getByText('Détails'))
  expect(screen.getByText('tools.example.com')).toBeVisible()
  expect(screen.getByText(/create.*accord/)).toBeVisible()
  expect(screen.getByText(/ce que vous écrivez/i)).toBeVisible()
  expect(screen.getByText(/sans votre clic/i)).toBeVisible()
})

it.each([
  ['none', /^Connecter/],
  ['reconnect', /^Reconnecter/],
  ['connected', null],
] as const)('my own account, %s: connecting is offered where the server is chosen (spec 056)', (connection, name) => {
  const mine = { ...server, connection }
  render(<ToolServerPicker orgId="acme" onConnected={vi.fn()} servers={[mine]} selected={mine} onSelect={vi.fn()} disabled={false} />)
  if (name === null) expect(screen.queryByRole('button')).not.toBeInTheDocument()
  else expect(screen.getByRole('button', { name })).toBeVisible()
})
