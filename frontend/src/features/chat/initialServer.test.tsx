import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import { json, mockFetch } from '../../test/fetch'
import { USABLE_DEFAULT_ONLY } from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const NOTION = {
  id: 'notion', name: 'Notion', host: 'mcp.example.test', level: 'standard', connection: 'connected',
  tools: [{ name: 'search', description: 'Cherche', kind: 'read' }],
}

it('« Utiliser » une application ouvre une discussion où elle est déjà choisie, et le dit (spec 057, AC-6)', async () => {
  mockFetch({
    'GET /api/agents': json([{ name: 'assistant', description: '' }]),
    'GET /api/tool-servers': json({ available: true, servers: [NOTION] }),
    'GET /api/agents/assistant/models': json(USABLE_DEFAULT_ONLY),
  })
  render(<ChatPanel orgId="acme" permissions={['agents:use']} initialAgent="assistant" initialServer="notion" />)
  expect(await screen.findByText(/Serveur externe : Notion/)).toBeVisible()
  expect(screen.getByText(/Vos messages peuvent lui être envoyés/)).toBeVisible()
  await userEvent.click(screen.getByRole('button', { name: 'Outils' }))
  expect(screen.getByLabelText('Serveur externe')).toHaveValue('notion')
})
