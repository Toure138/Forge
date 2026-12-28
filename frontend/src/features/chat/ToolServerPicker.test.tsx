import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { ToolServerChoice } from '../../lib/api'
import { ToolServerPicker } from './ToolServerPicker'

const server: ToolServerChoice = {
  id: 'tickets', name: 'Suivi des tickets', host: 'tools.example.com',
  level: 'confidential',
  tools: [{ name: 'search', description: 'Recherche', kind: 'read' },
    { name: 'create', description: 'Création', kind: 'action' }],
}

it('announces the server, tools, data destination and confirmation', async () => {
  const select = vi.fn()
  const { rerender } = render(<ToolServerPicker servers={[server]} selected={null} onSelect={select} disabled={false} />)
  expect(screen.getByLabelText('Serveur externe')).toHaveValue('')
  await userEvent.selectOptions(screen.getByLabelText('Serveur externe'), 'tickets')
  expect(select).toHaveBeenCalledWith('tickets')
  rerender(<ToolServerPicker servers={[server]} selected={server} onSelect={select} disabled />)
  expect(screen.getByLabelText('Serveur externe')).toBeDisabled()
  expect(screen.getByText('tools.example.com')).toBeVisible()
  expect(screen.getByText(/create.*accord/)).toBeVisible()
  expect(screen.getByText(/ce que vous écrivez/i)).toBeVisible()
  expect(screen.getByText(/sans votre clic/i)).toBeVisible()
})
