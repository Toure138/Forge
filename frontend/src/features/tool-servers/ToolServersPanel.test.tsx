import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { ToolServerAdmin } from '../../lib/api'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { TOOL_SERVER } from '../../test/toolServers'
import { ToolServersPanel } from './ToolServersPanel'

const server: ToolServerAdmin = {
  ...TOOL_SERVER,
  tools: [
    { name: 'search', description: 'Recherche', input_schema_text: '{}',
      fingerprint: 'new', declares_read_only: true, present: true,
      unusable_reason: null, open: false, kind: 'action', changed: true,
      approved: { description: 'Ancienne recherche', input_schema_text: '{}', fingerprint: 'old' } },
    { name: 'bad', description: 'Invalide', input_schema_text: '{}',
      fingerprint: 'bad', declares_read_only: null, present: true,
      unusable_reason: 'name_reserved', open: false, kind: 'action', changed: false, approved: null },
  ],
}
const path = '/api/tool-servers/manage'
const available = { available: true, allowed_hosts: ['tools.example.com'], max_servers: 10, servers: [server] }

describe('administration des serveurs', () => {
  it('explains unavailable connectors', async () => {
    mockFetch({ ['GET ' + path]: json({ ...available, available: false, servers: [] }) })
    render(<ToolServersPanel orgId="org" />)
    expect(await screen.findByText(/ne sont pas disponibles/i)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Ajouter' })).not.toBeInTheDocument()
  })

  it('requires a level, masks secrets and shows changes and unusable tools', async () => {
    const user = userEvent.setup()
    const fetch = mockFetch({
      ['GET ' + path]: json(available),
      'POST /api/tool-servers': json(server),
      'PUT /api/tool-servers/tickets/tools/search': json(server),
    })
    render(<ToolServersPanel orgId="org" />)
    expect(await screen.findByText('Secret enregistré')).toBeVisible()
    expect(screen.getByText('Modifié, à revoir')).toBeVisible()
    expect(screen.getByText('Ancienne recherche')).toBeVisible()
    expect(screen.getByText(/Nom réservé/i)).toBeVisible()
    expect(screen.getByText(/déclare lecture seule/i)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Ajouter' }))
    const level = screen.getByLabelText('Niveau')
    expect(level).toHaveValue('')
    expect(screen.getByLabelText('Secret partagé')).toHaveAttribute('type', 'password')
    await user.type(screen.getByLabelText('Nom'), 'Tickets')
    await user.type(screen.getByLabelText('Adresse HTTPS'), 'https://tools.example.com/mcp')
    expect(screen.getByRole('button', { name: 'Enregistrer' })).toBeDisabled()
    await user.selectOptions(level, 'standard')
    await user.click(screen.getByRole('button', { name: 'Enregistrer' }))
    expect(callsTo(fetch, 'POST /api/tool-servers')[0]?.body).toMatchObject({level: 'standard'})
  })
})

it('prevents a twenty-first tool opening and explains the read warning', async () => {
  const opened = Array.from({length: 20}, (_, i) => ({
    ...server.tools[0], name: 'read_' + i, open: true, changed: false, kind: 'read' as const,
  }))
  mockFetch({ ['GET ' + path]: json({...available, servers: [{...server, tools: [...opened, server.tools[0]]}]}) })
  render(<ToolServersPanel orgId="org" />)
  const open = await screen.findByRole('button', {name: 'Ouvrir search'})
  expect(open).toBeDisabled()
  await userEvent.selectOptions(screen.getByLabelText('Classement de search'), 'read')
  expect(screen.getAllByText(/sans vous demander/)).toHaveLength(21)
})

it('reports a server refusal using the translated code without the raw error', async () => {
  mockFetch({ ['GET ' + path]: json({...available, servers: []}),
    'POST /api/tool-servers': apiError(422, 'tool_server_host_not_allowed', 'SECRET_MARKER') })
  render(<ToolServersPanel orgId="org" />)
  await userEvent.click(await screen.findByRole('button', {name:'Ajouter'}))
  await userEvent.type(screen.getByLabelText('Nom'), 'Tickets')
  await userEvent.type(screen.getByLabelText('Adresse HTTPS'), 'https://other.example/mcp')
  await userEvent.selectOptions(screen.getByLabelText('Niveau'), 'standard')
  await userEvent.click(screen.getByRole('button', {name:'Enregistrer'}))
  expect(await screen.findByRole('alert')).toHaveTextContent(/pas autorisé/)
  expect(screen.queryByText('SECRET_MARKER')).not.toBeInTheDocument()
})

it('chacun avec son compte : ni secret, ni essai, avant de s’être connecté (spec 056, AC-2, AC-6)', async () => {
  const mine: ToolServerAdmin = {
    ...TOOL_SERVER, sign_in: 'person', connection: 'none', secret_set: false, scopes: ['read', 'write'],
  }
  mockFetch({
    ['GET ' + path]: [
      json({ ...available, servers: [mine] }),
      json({ ...available, servers: [{ ...mine, connection: 'connected' }] }),
    ],
    'POST /api/tool-servers/tickets/authorizations': apiError(502, 'tool_server_unreachable'),
  })
  const { unmount } = render(<ToolServersPanel orgId="org" />)
  expect(await screen.findByText('Chacun avec son compte')).toBeVisible()
  expect(screen.queryByText(/ecret/)).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: /^Tester/ })).toBeDisabled()
  expect(screen.queryByRole('button', { name: /Se déconnecter/ })).not.toBeInTheDocument()
  expect(screen.getByText('read, write')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: /^Connecter/ }))
  expect(await screen.findByRole('alert')).toBeVisible()
  unmount()
  render(<ToolServersPanel orgId="org" />)
  expect(await screen.findByRole('button', { name: /Se déconnecter/ })).toBeVisible()
  expect(screen.getByRole('button', { name: /^Tester/ })).toBeEnabled()
})

it('beaucoup d’outils : la liste reste ouverte, se cherche, et abrège les longs textes (spec 057, AC-5)', async () => {
  const long = 'Cherche dans vos pages. '.repeat(20)
  const tools = Array.from({ length: 12 }, (_, i) => ({
    ...server.tools[0], name: `tool_${i}`, description: i === 3 ? long : 'Court', changed: false, approved: null,
  }))
  const opened = tools.map((tool, i) => (i === 3 ? { ...tool, open: true } : tool))
  mockFetch({
    ['GET ' + path]: [
      json({ ...available, servers: [{ ...server, tools }] }),
      json({ ...available, servers: [{ ...server, tools: opened }] }),
    ],
    'PUT /api/tool-servers/tickets/tools/tool_3': json(server),
  })
  render(<ToolServersPanel orgId="org" />)
  const user = userEvent.setup()
  await user.type(await screen.findByRole('searchbox', { name: /Chercher un outil/ }), 'PAGES')
  expect(screen.getAllByRole('article')).toHaveLength(1)
  const whole = screen.getByRole('button', { name: /Tout lire/ })
  expect(whole).toHaveAttribute('aria-expanded', 'false')
  await user.click(whole)
  expect(screen.getByRole('button', { name: /Réduire/ })).toHaveAttribute('aria-expanded', 'true')
  await user.click(screen.getByRole('button', { name: 'Ouvrir tool_3' }))
  expect(await screen.findByRole('button', { name: 'Fermer tool_3' })).toBeVisible()
  await user.click(screen.getByText(/^Outils \(1/))
  expect(screen.getByText('Cherche dans vos pages.', { exact: false })).not.toBeVisible()
})

it('branchée sans outil ouvert : les premiers outils de lecture s’ouvrent d’un clic, en « Action » (spec 058, AC-9)', async () => {
  const tool = (name: string, reads: boolean | null = true) => ({
    name, description: name, input_schema_text: '{}', fingerprint: `f-${name}`, declares_read_only: reads,
    present: true, unusable_reason: null, open: false, kind: 'action' as const, changed: false, approved: null,
  })
  const tools = [
    tool('notion-get-self'), tool('notion-create-pages', false), tool('notion-search-trash', null), tool('notion-get-teams'),
    tool('notion-list-pages'), tool('notion-fetch'), tool('notion-view-version'), tool('notion-search'),
  ]
  const first = ['notion-search', 'notion-fetch', 'notion-get-self', 'notion-get-teams', 'notion-list-pages']
  const notion = { ...TOOL_SERVER, name: 'Notion', tools }
  const fetch = mockFetch({
    ['GET ' + path]: [
      json({ ...available, servers: [notion] }),
      json({ ...available, servers: [{ ...notion, tools: tools.map((one) => ({ ...one, open: first.includes(one.name) })) }] }),
    ],
    ...Object.fromEntries(first.map((name) => [`PUT /api/tool-servers/tickets/tools/${name}`, json(notion)])),
  })
  render(<ToolServersPanel orgId="org" />)
  const group = await screen.findByRole('group', { name: 'Premiers outils de Notion' })
  expect(within(group).getAllByRole('listitem').map((one) => one.textContent)).toEqual(first)
  await userEvent.click(within(group).getByRole('button', { name: 'Ouvrir ces 5 outils' }))
  expect(await screen.findByText('Outils (5/20 ouverts)')).toBeVisible()
  expect(screen.queryByRole('group', { name: 'Premiers outils de Notion' })).not.toBeInTheDocument()
  for (const name of first) {
    expect(callsTo(fetch, `PUT /api/tool-servers/tickets/tools/${name}`)[0]?.body).toEqual(
      { open: true, kind: 'action', fingerprint: `f-${name}` })
  }
})
