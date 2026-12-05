import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type CatalogModel, type Permission, type UsableModels, setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type Handler, apiError, callsTo, json, mockFetch, sse } from '../../test/fetch'
import { GEMINI_MODEL, OPUS_MODEL, USABLE_DEFAULT_ONLY } from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const ORG = 'org-acme'
const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const MEMBER: Permission[] = ['agents:use', 'organization:leave', 'organization:read']
const GUEST: Permission[] = ['organization:leave', 'organization:read']
const NO_AGENT = "Aucun agent ne vous est partagé pour l'instant."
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
  it('streams the assistant answer into the conversation', async () => {
    const spy = chatBackend({ [STREAM]: answer('Bonjour') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByRole('combobox', { name: 'Agent' })).toHaveValue('assistant')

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
      "Aucun modèle n'est utilisable pour cet agent dans votre organisation. Contactez un administrateur.",
    ],
    [
      'conversation_model_fixed',
      409,
      "Le modèle d'une conversation ne peut pas être changé. Démarrez une nouvelle conversation pour utiliser un autre modèle.",
    ],
  ] as const)('message propre à chaque refus [%s]', async (code, status, message) => {
    chatBackend({ [STREAM]: apiError(status, code, 'Raw server message.') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Agent' })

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
    await screen.findByRole('combobox', { name: 'Agent' })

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
      'Le modèle Gemini 3.5 Flash est momentanément indisponible. Réessayez plus tard ou démarrez une conversation avec un autre modèle.',
    )
  })

  it('Nouveau recharge les modèles utilisables', async () => {
    const spy = chatBackend({
      [MODELS]: [json(USABLE_DEFAULT_ONLY), json(BOTH)],
      [STREAM]: answer('Bonjour'),
    })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Agent' })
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
    await screen.findByRole('combobox', { name: 'Agent' })
    await send('Salut')

    expect(await screen.findByText(NO_AGENT)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
  })

  it('reuses the server thread_id', async () => {
    const spy = chatBackend({ [STREAM]: answer('Bonjour') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    await screen.findByRole('combobox', { name: 'Agent' })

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
    await screen.findByRole('combobox', { name: 'Agent' })
    await send('Salut')
    await screen.findByText('Bonjour')

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Agent' }), 'researcher')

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
    await screen.findByRole('combobox', { name: 'Agent' })

    await send('Salut')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "L'agent a rencontré une erreur. Réessayez.",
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
    expect(screen.getByText('Chargement des agents…')).toBeInTheDocument()
    expect(await screen.findByText('Aucun agent disponible.')).toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()

    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
    render(<ChatPanel orgId={ORG} permissions={MEMBER} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Le serveur est injoignable.')
  })
})
