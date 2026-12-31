import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Permission } from '../../lib/api'
import { json, mockFetch } from '../../test/fetch'
import { AGENT_JURIDIQUE, GEMINI_MODEL, GUEST_PERMISSIONS, KB_CONTRATS, MEMBER_PERMISSIONS } from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'
import { HOME_TITLE } from './ForgeConversation'

async function open(permissions: Permission[] = MEMBER_PERMISSIONS) {
  const usable = json({
    models: [GEMINI_MODEL],
    default_model_id: GEMINI_MODEL.id,
    confidential_scope: false,
    not_permitted_for_confidential: [],
  })
  const spy = mockFetch({
    'GET /api/configured-agents': json([
      { ...AGENT_JURIDIQUE, id: 'a-1', name: 'Mes ventes', is_favorite: true },
      { ...AGENT_JURIDIQUE, id: 'a-2', name: 'Autre', is_favorite: false },
    ]),
    'GET /api/configured-agents/a-1/models': usable,
    'GET /api/agents': json(['assistant', 'rag'].map((name) => ({ name, description: name }))),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': usable,
    'GET /api/agents/rag/models': usable,
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    'GET /api/forge': json({ knowledge_bases: [] }),
    'GET /api/agent-guide': json({ guide: null }),
  })
  render(<ChatPanel orgId="org-acme" permissions={permissions} forgeHome />)
  await screen.findByText(HOME_TITLE)
  return spy
}

afterEach(() => vi.restoreAllMocks())

describe("l'accueil (spec 050, AC-1, AC-2)", () => {
  it('propose deux gestes, et le fichier choisi attend son niveau', async () => {
    await open()
    expect(screen.getByRole('button', { name: 'Créer mon assistant' })).toBeVisible()
    expect(screen.getByPlaceholderText('Par exemple, je veux suivre mes ventes')).toBeVisible()
    const file = new File(['Article;Montant\nRiz;12500'], 'ventes.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByLabelText('Poser une question sur un fichier'), file)
    expect(await screen.findByRole('list', { name: 'Fichiers à joindre' })).toHaveTextContent('ventes.csv')
  })

  it('montre les favoris seulement, et en ouvre un', async () => {
    await open()
    const mine = within(screen.getByRole('list', { name: 'Mes assistants' }))
    expect(mine.getAllByRole('button').map((one) => one.textContent)).toEqual(['Mes ventes'])
    await userEvent.click(mine.getByRole('button', { name: 'Mes ventes' }))
    expect(await screen.findByRole('heading', { name: /Mes ventes/ })).toBeInTheDocument()
    expect(screen.getByLabelText('Message')).toHaveFocus()
  })

  it('sans le droit de créer ni de joindre : aucun geste, le champ reste', async () => {
    await open([...GUEST_PERMISSIONS, 'agents:use'])
    expect(screen.queryByRole('button', { name: 'Créer mon assistant' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Poser une question sur un fichier')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Message')).toBeEnabled()
  })
})
