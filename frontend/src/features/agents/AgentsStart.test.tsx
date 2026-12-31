import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { ConfiguredAgentSummary } from '../../lib/api'
import { type Handler, callsTo, json, mockFetch } from '../../test/fetch'
import {
  AGENT_JURIDIQUE,
  ALICE,
  AS_MEMBER,
  LAUNCH_PREVIEW,
  USABLE_DEFAULT_ONLY,
  WORKFLOW,
} from '../../test/fixtures'
import { PROPOSAL_OPTIONS } from '../../test/proposal'
import { LAUNCH, LISTED, METHOD, STANDING, STANDS } from '../../test/method'
import { AgentsPanel, type AgentsStart } from './AgentsPanel'

const RECEIVED: ConfiguredAgentSummary = { ...AGENT_JURIDIQUE, is_owner: false, owner_name: 'Eve' }

/** The agents, opened by a card of « Forge » (spec 040, FR-9): already filled in, nothing done. */
function show(start: AgentsStart, routes: Record<string, Handler> = {}) {
  const fetch = mockFetch({
    'GET /api/configured-agents': json([RECEIVED]),
    'GET /api/workflows': json([WORKFLOW, LISTED]),
    [`GET /api/workflows/${WORKFLOW.id}/launch`]: json(LAUNCH_PREVIEW),
    [STANDS]: json(STANDING),
    'GET /api/agents/rag/models': json(USABLE_DEFAULT_ONLY),
    'GET /api/knowledge-bases': json([]),
    [`GET /api/workflows/${WORKFLOW.id}/models`]: json(USABLE_DEFAULT_ONLY),
    'GET /api/workflow-proposals/options': json(PROPOSAL_OPTIONS),
    ...routes,
  })
  render(
    <AgentsPanel
      organization={AS_MEMBER}
      currentUser={{ id: ALICE.user_id, name: ALICE.name }}
      onChat={vi.fn()}
      onConversation={vi.fn()}
      start={start}
    />,
  )
  return fetch
}

afterEach(() => vi.restoreAllMocks())

it('un workflow s’ouvre à son lancement, avec les réponses déjà dites', async () => {
  const fetch = show({ to: 'launch', workflowId: WORKFLOW.id, answers: ['Bail', null] })
  expect(await screen.findByRole('textbox', { name: /^Type de contrat/ })).toHaveValue('Bail')
  expect(screen.getByRole('textbox', { name: /^Points à comparer/ })).toHaveValue('')
  expect(screen.getByRole('button', { name: /^Lancer \(/ })).toBeInTheDocument()
  expect(fetch.mock.calls.every(([, init]) => (init?.method ?? 'GET') === 'GET')).toBe(true)
})

it('une méthode aussi, sans rien préparer', async () => {
  const fetch = show({ to: 'launch', workflowId: METHOD, answers: ['novembre'] })
  expect(await screen.findByRole('textbox', { name: 'Quel mois ?' })).toHaveValue('novembre')
  expect(callsTo(fetch, LAUNCH)).toEqual([])
})

it('un workflow qui n’est plus là : les listes', async () => {
  show({ to: 'launch', workflowId: 'gone', answers: [] })
  expect(await screen.findByRole('button', { name: 'Les miens' })).toBeInTheDocument()
})

it('le besoin et les instructions sont repris, à relire', async () => {
  show({ to: 'describe', need: 'Comparer mes contrats' })
  expect(await screen.findByRole('textbox', { name: 'Votre besoin' })).toHaveValue(
    'Comparer mes contrats',
  )
})

it('un nouvel assistant commence avec la demande pour instructions', async () => {
  const fetch = show({ to: 'new_agent', instructions: 'Un assistant pour les congés' })
  await userEvent.click(await screen.findByRole('button', { name: /Instructions/ }))
  expect(await screen.findByRole('textbox', { name: /^Instructions/ })).toHaveValue(
    'Un assistant pour les congés',
  )
  expect(callsTo(fetch, 'POST /api/configured-agents')).toEqual([])
})

it('un assistant reçu s’ouvre dans sa liste, sur sa fiche', async () => {
  show({ to: 'item', id: RECEIVED.id })
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Partagés avec moi' })).toHaveAttribute(
      'aria-pressed',
      'true',
    ),
  )
  const sheet = within(screen.getByRole('complementary', { name: "Fiche de l'assistant" }))
  expect(sheet.getByText(RECEIVED.name)).toBeInTheDocument()
})
