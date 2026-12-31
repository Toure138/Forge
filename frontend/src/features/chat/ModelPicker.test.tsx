import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { CatalogModel, UsableModels } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { ModelPicker } from './ModelPicker'
import { canStartConversation, useUsableModels } from './useUsableModels'

// Test data local to this file (tasks.md, T033).
const ORG = 'org-acme'
const OPUS: CatalogModel = {
  id: 'anthropic:claude-opus-5-5',
  provider: 'anthropic',
  display_name: 'Claude Opus 5.5',
  description: "Modèle le plus capable d'Anthropic.",
  capabilities: ['reasoning', 'streaming', 'tools'],
  context_window: 1_000_000,
  pricing: 'per_token',
  cost: { input_usd_per_mtok: 4, output_usd_per_mtok: 20 },
  data_destination: 'anthropic',
  status: 'available',
}
const GEMINI: CatalogModel = {
  ...OPUS,
  id: 'google_genai:gemini-3.5-flash',
  provider: 'google_genai',
  display_name: 'Gemini 3.5 Flash',
  description: 'Modèle rapide de Google.',
  // Not confirmed on the official pricing page yet (review M1): no figure.
  pricing: 'unconfirmed',
  cost: null,
  data_destination: 'google',
}
const QWEN: CatalogModel = {
  ...OPUS,
  id: 'ollama:qwen3:1.7b',
  provider: 'ollama',
  display_name: 'Qwen3 1.7B (local)',
  description: 'Modèle local.',
  capabilities: ['streaming', 'tools'],
  pricing: 'platform',
  cost: null,
  data_destination: 'platform',
}
const NO_MODEL =
  "Aucun modèle n'est utilisable pour cet assistant dans votre organisation. Contactez un administrateur."
const NO_DEFAULT = /Le modèle par défaut de votre organisation n'est pas utilisable pour cet assistant/

const usable = (models: CatalogModel[], defaultId: string | null): UsableModels => ({
  models,
  default_model_id: defaultId,
  confidential_scope: false,
  not_permitted_for_confidential: [],
})

/** The picker as the chat uses it: the hook's state, and sending blocked without a model. */
function Harness({
  agent = 'assistant',
  knowledgeBaseIds,
}: {
  agent?: string
  knowledgeBaseIds?: readonly string[]
}) {
  const { state, selected, select } = useUsableModels(
    ORG,
    { kind: 'builtin', name: agent },
    knowledgeBaseIds,
  )
  return (
    <div>
      <ModelPicker state={state} selected={selected} onSelect={select} />
      <button type="button" disabled={!canStartConversation(state, selected)}>
        Envoyer
      </button>
    </div>
  )
}

const details = () => screen.getByRole('group', { name: 'Détails du modèle' })

afterEach(() => vi.restoreAllMocks())

describe('ModelPicker', () => {
  it('lists usable models with the default preselected', async () => {
    mockFetch({
      'GET /api/agents/assistant/models': json(usable([OPUS, GEMINI, QWEN], GEMINI.id)),
    })
    render(<Harness />)

    expect(screen.getByText('Chargement des modèles…')).toBeInTheDocument()
    const select = await screen.findByRole('combobox', { name: 'Modèle' })
    expect(select).toHaveValue(GEMINI.id)
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Claude Opus 5.5 · Anthropic',
      'Gemini 3.5 Flash · Google',
      'Qwen3 1.7B (local) · Local (Ollama)',
    ])
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled()
  })

  it('shows provider, data destination and cost of the selected model', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([OPUS, QWEN], OPUS.id)) })
    render(<Harness />)
    await screen.findByRole('combobox', { name: 'Modèle' })

    expect(details()).toHaveTextContent('Anthropic')
    expect(details()).toHaveTextContent('Vos messages sont envoyés à Anthropic.')
    expect(details()).toHaveTextContent('4 $ / 20 $ par million de tokens (entrée / sortie)')

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Modèle' }), QWEN.id)

    expect(details()).toHaveTextContent('Local (Ollama)')
    expect(details()).toHaveTextContent(
      "Vos messages restent sur l'infrastructure de la plateforme.",
    )
    expect(details()).toHaveTextContent('Hébergé par la plateforme, sans facturation au token')
    expect(details()).not.toHaveTextContent('Anthropic')
  })

  it('shows the name alone, and the rest to who asks for it', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([OPUS], OPUS.id)) })
    render(<Harness />)

    expect(await screen.findByText(OPUS.display_name)).toBeVisible()
    expect(screen.getByText('Vos messages sont envoyés à Anthropic.')).not.toBeVisible()
    await userEvent.click(screen.getByText('Détails'))
    expect(screen.getByText('Vos messages sont envoyés à Anthropic.')).toBeVisible()
  })

  it('an unconfirmed price is shown as not communicated, without any figure', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([OPUS, GEMINI], GEMINI.id)) })
    render(<Harness />)
    await screen.findByRole('combobox', { name: 'Modèle' })

    expect(details()).toHaveTextContent('Vos messages sont envoyés à Google.')
    expect(details()).toHaveTextContent('Coût indicatif : Prix non communiqué')
    expect(details()).not.toHaveTextContent('$')
  })

  it('a single model is shown without a select', async () => {
    // Even when the organization's default is not usable here: the only model is the choice.
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([GEMINI], null)) })
    render(<Harness />)

    expect(await screen.findByText('Gemini 3.5 Flash')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
    expect(details()).toHaveTextContent('Vos messages sont envoyés à Google.')
    expect(screen.queryByText(NO_DEFAULT)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled()
  })

  it('no usable model: explanation and sending disabled', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([], null)) })
    render(<Harness />)

    expect(await screen.findByText(NO_MODEL)).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
  })

  it('no default: nothing preselected, sending blocked with an explanation', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([OPUS, GEMINI], null)) })
    render(<Harness />)

    const select = await screen.findByRole('combobox', { name: 'Modèle' })
    expect(select).toHaveValue('')
    expect(screen.getByText(NO_DEFAULT)).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Détails du modèle' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()

    await userEvent.selectOptions(select, GEMINI.id)

    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled()
    expect(screen.queryByText(NO_DEFAULT)).not.toBeInTheDocument()
    expect(details()).toHaveTextContent('Google')
  })

  it('shows the error of the list, translated', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': apiError(503, 'unavailable') })
    render(<Harness />)

    expect(await screen.findByRole('alert')).toHaveTextContent('Une erreur est survenue.')
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
  })

  it('operable with the keyboard', async () => {
    mockFetch({ 'GET /api/agents/assistant/models': json(usable([OPUS, GEMINI], OPUS.id)) })
    render(<Harness />)
    const select = await screen.findByRole('combobox', { name: 'Modèle' })

    await userEvent.tab()
    expect(select).toHaveFocus()
    // A native <select>: the browser handles the arrows; jsdom does not, so the choice is made
    // on the focused control.
    await userEvent.selectOptions(select, GEMINI.id)
    expect(details()).toHaveTextContent('Google')
    await userEvent.tab()
    expect(screen.getByText('Détails')).toHaveFocus()
    await userEvent.tab()
    expect(screen.getByRole('button', { name: 'Envoyer' })).toHaveFocus()
  })

  it('useUsableModels loads the models of the agent in the active organization', async () => {
    const spy = mockFetch({
      'GET /api/agents/assistant/models': [
        json(usable([OPUS, GEMINI], OPUS.id)),
        json(usable([GEMINI], GEMINI.id)),
      ],
    })
    const { result } = renderHook(() =>
      useUsableModels(ORG, { kind: 'builtin', name: 'assistant' }),
    )

    expect(result.current.state).toEqual({ status: 'loading' })
    await waitFor(() => expect(result.current.state.status).toBe('ready'))
    expect(result.current.selected).toBe(OPUS.id)
    expect(callsTo(spy, 'GET /api/agents/assistant/models')[0].headers.get('X-Organization-Id')).toBe(
      ORG,
    )

    act(() => result.current.select(GEMINI.id))
    expect(result.current.selected).toBe(GEMINI.id)

    // Reloaded (a new conversation): the choice is forgotten, the new list applies.
    act(() => result.current.reload())
    expect(result.current.state).toEqual({ status: 'loading' })
    await waitFor(() => expect(result.current.state.status).toBe('ready'))
    expect(result.current.state).toEqual({
      status: 'ready',
      models: [GEMINI],
      defaultModelId: GEMINI.id,
      confidentialScope: false,
      notPermittedForConfidential: [],
    })
    expect(result.current.selected).toBe(GEMINI.id)
    expect(callsTo(spy, 'GET /api/agents/assistant/models')).toHaveLength(2)
  })

  describe('assistant configuré (spec 009)', () => {
    const AGENT = '99999999-9999-4999-8999-999999999999'
    const AGENT_MODELS = `GET /api/configured-agents/${AGENT}/models`

    it('aucune présélection sans défaut utilisable, même avec un seul modèle', async () => {
      // FR-13: no fallback. The person chooses, even when there is only one choice.
      const spy = mockFetch({ [AGENT_MODELS]: json(usable([GEMINI], null)) })
      const { result } = renderHook(() =>
        useUsableModels(ORG, { kind: 'configured', id: AGENT }),
      )
      await waitFor(() => expect(result.current.state.status).toBe('ready'))

      expect(result.current.selected).toBeNull()
      expect(result.current.mustChoose).toBe(true)
      expect(canStartConversation(result.current.state, result.current.selected)).toBe(false)

      act(() => result.current.select(GEMINI.id))
      expect(result.current.selected).toBe(GEMINI.id)
      const [call] = callsTo(spy, AGENT_MODELS)
      expect(call.headers.get('X-Organization-Id')).toBe(ORG)
      expect([...call.query.keys()]).toEqual([])
    })

    it('le défaut utilisable est présélectionné', async () => {
      mockFetch({ [AGENT_MODELS]: json(usable([OPUS, GEMINI], GEMINI.id)) })
      const { result } = renderHook(() =>
        useUsableModels(ORG, { kind: 'configured', id: AGENT }),
      )
      await waitFor(() => expect(result.current.selected).toBe(GEMINI.id))
      expect(result.current.mustChoose).toBe(false)
    })
  })

  describe('agent RAG (spec 004)', () => {
    const RAG_MODELS = 'GET /api/agents/rag/models'
    /** A scope holding the confidential base « RH »: only the local model is permitted. */
    const confidential = (models: CatalogModel[], left: CatalogModel[]): UsableModels => ({
      models,
      default_model_id: null,
      confidential_scope: true,
      not_permitted_for_confidential: left,
    })

    it('aucune base choisie : aucun appel, envoi bloqué', () => {
      const spy = mockFetch({})
      render(<Harness agent="rag" knowledgeBaseIds={[]} />)

      expect(screen.getByText("Choisissez d'abord les bases de la conversation.")).toBeInTheDocument()
      expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
      expect(spy).not.toHaveBeenCalled()
    })

    it("explication : Claude n'est pas permis pour les bases confidentielles", async () => {
      const spy = mockFetch({ [RAG_MODELS]: json(confidential([QWEN], [OPUS, GEMINI])) })
      render(<Harness agent="rag" knowledgeBaseIds={['kb-rh', 'kb-contrats']} />)

      // The only permitted model is the choice, shown without a select (AC-84).
      expect(await screen.findByText('Qwen3 1.7B (local)')).toBeInTheDocument()
      expect(screen.queryByRole('combobox', { name: 'Modèle' })).not.toBeInTheDocument()
      expect(details()).toHaveTextContent(
        "Vos messages restent sur l'infrastructure de la plateforme.",
      )
      const why = screen.getByRole('list', { name: 'Modèles non permis pour ces bases' })
      expect(within(why).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
        "Claude Opus 5.5 n'est pas permis pour les bases confidentielles dans votre organisation.",
        "Gemini 3.5 Flash n'est pas permis pour les bases confidentielles dans votre organisation.",
      ])
      expect(screen.queryByText(NO_DEFAULT)).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Envoyer' })).toBeEnabled()
      const [call] = callsTo(spy, RAG_MODELS)
      expect(call.query.getAll('knowledge_base_ids')).toEqual(['kb-rh', 'kb-contrats'])
      expect(call.headers.get('X-Organization-Id')).toBe(ORG)
    })

    it('aucun modèle permis : contacter un administrateur', async () => {
      // AC-68: none of the allowed models is permitted for the confidential bases.
      mockFetch({ [RAG_MODELS]: json(confidential([], [OPUS])) })
      render(<Harness agent="rag" knowledgeBaseIds={['kb-rh']} />)

      expect(await screen.findByRole('alert')).toHaveTextContent(
        messageFor('no_confidential_model'),
      )
      expect(
        screen.getByText(
          "Aucun modèle n'est permis pour les bases confidentielles dans votre organisation. Contactez un administrateur.",
        ),
      ).toBeInTheDocument()
      expect(screen.queryByText(NO_MODEL)).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
    })

    it('portée confidentielle sans aucun modèle utilisable : message de la 003', async () => {
      // Nothing is usable at all, permitted or not: the confidentiality is not the reason.
      mockFetch({ [RAG_MODELS]: json(confidential([], [])) })
      render(<Harness agent="rag" knowledgeBaseIds={['kb-rh']} />)

      expect(await screen.findByText(NO_MODEL)).toBeInTheDocument()
      expect(screen.queryByText(messageFor('no_confidential_model'))).not.toBeInTheDocument()
    })

    it('bases standard : aucune explication', async () => {
      mockFetch({ [RAG_MODELS]: json(usable([OPUS, QWEN], OPUS.id)) })
      render(<Harness agent="rag" knowledgeBaseIds={['kb-contrats']} />)

      expect(await screen.findByRole('combobox', { name: 'Modèle' })).toHaveValue(OPUS.id)
      expect(
        screen.queryByRole('list', { name: 'Modèles non permis pour ces bases' }),
      ).not.toBeInTheDocument()
      expect(screen.queryByText(/pas permis/)).not.toBeInTheDocument()
    })

    it('useUsableModels recharge la liste quand les bases changent', async () => {
      const spy = mockFetch({
        [RAG_MODELS]: [
          json(usable([OPUS, QWEN], OPUS.id)),
          json(confidential([QWEN], [OPUS])),
        ],
      })
      const { result, rerender } = renderHook(
        ({ ids }: { ids: readonly string[] }) =>
          useUsableModels(ORG, { kind: 'builtin', name: 'rag' }, ids),
        { initialProps: { ids: [] as readonly string[] } },
      )

      expect(result.current.state).toEqual({ status: 'needs_bases' })
      expect(result.current.selected).toBeNull()
      rerender({ ids: ['kb-contrats'] })
      await waitFor(() => expect(result.current.state.status).toBe('ready'))
      expect(result.current.selected).toBe(OPUS.id)

      rerender({ ids: ['kb-contrats', 'kb-rh'] })
      await waitFor(() =>
        expect(result.current.state).toMatchObject({ status: 'ready', confidentialScope: true }),
      )
      // Claude is no longer usable: the local model, the only one left, is chosen.
      expect(result.current.selected).toBe(QWEN.id)
      expect(callsTo(spy, RAG_MODELS).map((c) => c.query.getAll('knowledge_base_ids'))).toEqual([
        ['kb-contrats'],
        ['kb-contrats', 'kb-rh'],
      ])

      // Back to no base: nothing is asked, nothing can start.
      rerender({ ids: [] })
      expect(result.current.state).toEqual({ status: 'needs_bases' })
      expect(callsTo(spy, RAG_MODELS)).toHaveLength(2)
    })
  })
})
