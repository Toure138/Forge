import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type ChoiceView, type Permission, type UsableModels, setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { ev } from '../../test/analysis'
import { openAdd } from '../../test/composer'
import { type Handler, apiError, callsTo, json, mockFetch, sse } from '../../test/fetch'
import {
  GEMINI_MODEL,
  KB_CONTRATS,
  MEMBER_PERMISSIONS,
  OPUS_MODEL,
  refusedByLimit,
} from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const ORG = 'org-acme'
const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const CHOOSE = 'POST /api/choices'
const DIRECT = 'POST /api/agents/assistant/stream'
const QUESTION = 'POST /api/agents/rag/stream'
const REQUEST = 'Quel est le préavis ?'

const ref = ({ id, display_name, provider }: typeof OPUS_MODEL) => ({ id, display_name, provider })
const USABLE: UsableModels = {
  models: [GEMINI_MODEL, OPUS_MODEL],
  default_model_id: GEMINI_MODEL.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}
const ASKED: ChoiceView = {
  mode: 'question',
  agent: 'rag',
  rule: 'one_answer',
  mode_by: 'automatic',
  model: ref(GEMINI_MODEL),
  model_by: 'automatic',
  max_cost_usd: 0.03,
  cost_of: 'answer',
  suggested: null,
  needs_bases: false,
}
const WITHOUT_BASES: ChoiceView = {
  ...ASKED,
  mode: 'direct',
  agent: 'assistant',
  rule: 'no_document',
  cost_of: 'call',
}
const metadata = ev('metadata', { thread_id: THREAD, model: ref(GEMINI_MODEL) })
const answered = sse(metadata + ev('token', { text: 'Bonjour' }) + ev('done'))
const verified = sse(
  metadata +
    ev('final', {
      text: 'Trois mois.',
      outcome: 'answered',
      citations: [],
      message_id: '99999999-9999-4999-8999-999999999999',
    }) +
    ev('done'),
)

type Routes = Record<string, Handler | Handler[]>

/** The chat, open on « Automatique ». */
async function open(routes: Routes, permissions: Permission[] = MEMBER_PERMISSIONS) {
  const spy = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/agents': json(
      ['analyst', 'assistant', 'mission', 'rag'].map((name) => ({ name, description: name })),
    ),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': json(USABLE),
    'GET /api/agents/rag/models': json(USABLE),
    'GET /api/agents/analyst/models': json(USABLE),
    'GET /api/agents/mission/models': json(USABLE),
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    ...routes,
  })
  render(<ChatPanel orgId={ORG} permissions={permissions} />)
  await userEvent.selectOptions(
    await screen.findByRole('combobox', { name: 'Agent' }),
    'Automatique',
  )
  return spy
}
const field = () => screen.getByLabelText('Message')
const chooseBase = async () => {
  await openAdd()
  await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
}
const send = async (text = REQUEST) => {
  await userEvent.type(field(), text)
  await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
}
const bodies = (spy: Awaited<ReturnType<typeof open>>, route: string) =>
  callsTo(spy, route).map((call) => call.body)

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('« Automatique » (spec 038)', () => {
  it('choisit, le dit en une ligne, puis envoie avec ce modèle (FR-3, AC-2)', async () => {
    const spy = await open({ [CHOOSE]: json(ASKED), [QUESTION]: verified })
    expect(screen.getByRole('combobox', { name: 'Mode' })).toHaveDisplayValue('Automatique')
    expect(screen.getByRole('combobox', { name: 'Modèle' })).toHaveDisplayValue('Automatique')
    await chooseBase()
    await send()

    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
    expect(bodies(spy, CHOOSE)).toEqual([
      { message: REQUEST, knowledge_base_ids: [KB_CONTRATS.id] },
    ])
    expect(bodies(spy, QUESTION)).toEqual([
      {
        message: REQUEST,
        model_id: GEMINI_MODEL.id,
        knowledge_base_ids: [KB_CONTRATS.id],
        automatic: true,
      },
    ])
    const line = /^Question sur documents · Gemini 3.5 Flash · 0,03\s\$ au plus$/
    // In sight, and told to a screen reader (FR-16).
    const [told, seen] = screen.getAllByText(line)
    expect(told).toHaveAttribute('role', 'status')
    expect(seen).toBeVisible()
    expect(screen.getByText('Bases : Contrats')).toBeInTheDocument()
    expect(screen.getByText(/attend une réponse précise/)).not.toBeVisible()
    // The keyboard stays where it was: the next question may be typed at once.
    expect(field()).toHaveFocus()
    expect(field()).toHaveValue('')
  })

  it('une réponse directe ne donne aucune base', async () => {
    const spy = await open({ [CHOOSE]: json(WITHOUT_BASES), [DIRECT]: answered })
    await chooseBase()
    await send('Bonjour')
    await waitFor(() =>
      expect(bodies(spy, DIRECT)).toEqual([
        { message: 'Bonjour', model_id: GEMINI_MODEL.id, automatic: true },
      ]),
    )
    expect(await screen.findByText('Bases non lues : Contrats')).toBeInTheDocument()
  })

  it('sans base : rien ne part, le texte revient et le choix des bases s’ouvre', async () => {
    const spy = await open({
      [CHOOSE]: [json({ ...ASKED, needs_bases: true }), json(ASKED)],
      [QUESTION]: verified,
    })
    await send()

    const told = 'Question sur documents : choisissez les bases à lire, puis envoyez.'
    expect((await screen.findAllByText(told))[0]).toHaveAttribute('role', 'status')
    expect(field()).toHaveValue(REQUEST)
    expect(callsTo(spy, QUESTION)).toHaveLength(0)
    expect(screen.queryByText(/fichiers joints/)).toBeNull()
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
  })

  it('« Changer » refait la demande ailleurs, avec les mêmes bases (FR-4)', async () => {
    const mine: ChoiceView = {
      ...ASKED,
      rule: 'person',
      mode_by: 'person',
      model: ref(OPUS_MODEL),
      model_by: 'person',
    }
    const spy = await open({
      [CHOOSE]: [json(WITHOUT_BASES), json(mine)],
      [DIRECT]: answered,
      [QUESTION]: verified,
    })
    await chooseBase()
    await send()
    await screen.findByText('Bonjour')

    // With the keyboard only (FR-16).
    screen.getByRole('button', { name: 'Changer' }).focus()
    await userEvent.keyboard('{Enter}')
    const change = within(screen.getByRole('group', { name: 'Changer le mode ou le modèle' }))
    const redo = change.getByRole('button', { name: 'Refaire dans une nouvelle discussion' })
    expect(redo).toHaveAttribute('aria-disabled', 'true')
    await userEvent.selectOptions(change.getByRole('combobox', { name: 'Mode' }), 'question')
    const model = change.getByRole('combobox', { name: 'Modèle' })
    await waitFor(() => expect(within(model).getAllByRole('option').length).toBeGreaterThan(1))
    await userEvent.selectOptions(model, OPUS_MODEL.id)
    redo.focus()
    await userEvent.keyboard('{Enter}')

    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
    expect(bodies(spy, CHOOSE)[1]).toEqual({
      message: REQUEST,
      knowledge_base_ids: [KB_CONTRATS.id],
      mode: 'question',
      model_id: OPUS_MODEL.id,
    })
    // The model is the person's: nothing is left to Forge.
    expect(bodies(spy, QUESTION)).toEqual([
      { message: REQUEST, model_id: OPUS_MODEL.id, knowledge_base_ids: [KB_CONTRATS.id] },
    ])
    expect(screen.queryByText('Bonjour')).toBeNull()
    expect(field()).toHaveFocus()

    // « Nouveau » is automatic again.
    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))
    expect(screen.getByRole('combobox', { name: 'Mode' })).toHaveDisplayValue('Automatique')
    expect(screen.queryByText('Trois mois.')).toBeNull()
  })

  it('une demande peu claire : une suite proposée, jamais lancée seule (FR-1)', async () => {
    const spy = await open({
      [CHOOSE]: [
        json({ ...ASKED, rule: 'unclear', suggested: 'analysis' }),
        json({ ...ASKED, needs_bases: true, mode: 'analysis', agent: 'analyst' }),
      ],
      [QUESTION]: verified,
    })
    await chooseBase()
    await send()
    await screen.findByText('Trois mois.')
    expect(callsTo(spy, CHOOSE)).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Aller plus loin : Analyse' }))
    await waitFor(() => expect(bodies(spy, CHOOSE)[1]).toMatchObject({ mode: 'analysis' }))
  })

  it('refus du choix : pourquoi, et le texte revient', async () => {
    const spy = await open({ [CHOOSE]: apiError(503, 'model_unavailable') })
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('model_unavailable'))
    expect(field()).toHaveValue(REQUEST)
    expect(callsTo(spy, DIRECT)).toHaveLength(0)
  })

  it('refus de l’envoi par une limite : la demande revient dans son champ', async () => {
    await open({ [CHOOSE]: json(WITHOUT_BASES), [DIRECT]: refusedByLimit() })
    await send()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    await waitFor(() => expect(field()).toHaveValue(REQUEST))
  })

  it('« Arrêter » pendant le choix : rien n’est envoyé', async () => {
    const spy = await open({ [CHOOSE]: () => new Promise<Response>(() => {}) })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Arrêter' }))
    expect(await screen.findByRole('button', { name: 'Envoyer' })).toBeInTheDocument()
    expect(callsTo(spy, DIRECT)).toHaveLength(0)
  })

  it('sans knowledge_bases:use : ni bases, ni mode qui les lit', async () => {
    const permissions = MEMBER_PERMISSIONS.filter((one) => one !== 'knowledge_bases:use')
    const spy = await open({ [CHOOSE]: json(WITHOUT_BASES), [DIRECT]: answered }, permissions)
    const mode = screen.getByRole('combobox', { name: 'Mode' })
    expect(within(mode).getAllByRole('option').map((one) => one.textContent)).toEqual([
      'Automatique',
      'Réponse directe',
    ])
    expect(screen.queryByRole('button', { name: 'Ajouter' })).toBeNull()
    expect(callsTo(spy, 'GET /api/knowledge-bases')).toHaveLength(0)
  })
})
