import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type ModelRanks, type OrganizationModel, type OrganizationModels, setCsrfToken } from '../../lib/api'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { ModelsPanel } from './ModelsPanel'

// Test data local to this file (tasks.md, T034). Keys are recognizable canaries: never shown.
const ORG = 'org-acme'
const OPUS: OrganizationModel = {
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
  allowed: true,
  is_default: true,
  confidential: false,
}
const GEMINI: OrganizationModel = {
  ...OPUS,
  id: 'google_genai:gemini-3.5-flash',
  provider: 'google_genai',
  display_name: 'Gemini 3.5 Flash',
  description: 'Modèle rapide de Google.',
  context_window: 1_048_576,
  // Not confirmed on the official pricing pages yet (review M1): no figure.
  pricing: 'unconfirmed',
  cost: null,
  data_destination: 'google',
  allowed: false,
  is_default: false,
}
const GPT: OrganizationModel = {
  ...OPUS,
  id: 'openai:gpt-5.5',
  provider: 'openai',
  display_name: 'GPT-5.5',
  description: "Modèle de raisonnement d'OpenAI.",
  pricing: 'unconfirmed',
  cost: null,
  data_destination: 'openai',
  status: 'provider_not_configured',
  allowed: false,
  is_default: false,
}
const QWEN: OrganizationModel = {
  ...OPUS,
  id: 'ollama:qwen3:1.7b',
  provider: 'ollama',
  display_name: 'Qwen3 1.7B (local)',
  description: 'Modèle local.',
  capabilities: ['streaming', 'tools'],
  context_window: 16_384,
  pricing: 'platform',
  cost: null,
  data_destination: 'platform',
  allowed: false,
  is_default: false,
}

const NO_RANK: ModelRanks = { fast: null, balanced: null, strong: null }
const rules = (models: OrganizationModel[], defaultId: string): OrganizationModels => ({
  models,
  providers: [
    { provider: 'anthropic', configured: true },
    { provider: 'google_genai', configured: true },
    { provider: 'openai', configured: false },
    { provider: 'ollama', configured: true },
  ],
  default_model_id: defaultId,
  ranks: NO_RANK,
})
const INITIAL = rules([OPUS, GEMINI, GPT, QWEN], OPUS.id)

const table = () => screen.getByRole('table', { name: 'Catalogue des modèles' })
const row = (name: RegExp) => within(table()).getByRole('row', { name })
const allow = (name: string) => screen.getByRole('checkbox', { name: `Autoriser ${name}` })
const byDefault = (name: string) =>
  screen.queryByRole('radio', { name: `Modèle par défaut : ${name}` })
const permit = (name: string) =>
  screen.queryByRole('checkbox', { name: `Permettre ${name} pour les bases confidentielles` })
const save = () => screen.getByRole('button', { name: 'Enregistrer' })

beforeEach(() => setCsrfToken('csrf-bob'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('ModelsPanel', () => {
  it('affiche fournisseur, capacités, contexte, coût et destination', async () => {
    const spy = mockFetch({ 'GET /api/organization/models': json(INITIAL) })
    render(<ModelsPanel orgId={ORG} />)

    expect(screen.getByText('Chargement des modèles…')).toBeInTheDocument()
    const opus = await screen.findByRole('row', { name: /Claude Opus 5.5/ })
    expect(opus).toHaveTextContent('Anthropic')
    expect(opus).toHaveTextContent('Disponible')
    // Sorted by the server.
    expect(opus).toHaveTextContent("Réflexion, Réponse en flux, Appels d'outils")
    expect(opus.textContent?.replace(/\s/g, ' ')).toContain('1 000 000 tokens')
    expect(opus).toHaveTextContent('4 $ / 20 $ par million de tokens (entrée / sortie)')
    expect(opus).toHaveTextContent('Vos messages sont envoyés à Anthropic.')
    const qwen = row(/Qwen3 1.7B/)
    expect(qwen).toHaveTextContent('Local (Ollama)')
    expect(qwen).toHaveTextContent('Hébergé par la plateforme, sans facturation au token')
    expect(qwen).toHaveTextContent("Vos messages restent sur l'infrastructure de la plateforme.")
    expect(row(/GPT-5.5/)).toHaveTextContent('Fournisseur non configuré')
    // FR-1 amended (review M1): an unconfirmed price is not communicated, without any figure.
    for (const name of [/Gemini 3.5 Flash/, /GPT-5.5/]) {
      expect(row(name)).toHaveTextContent('Prix non communiqué')
      expect(row(name)).not.toHaveTextContent('$')
    }
    expect(allow('Claude Opus 5.5')).toBeChecked()
    expect(byDefault('Claude Opus 5.5')).toBeChecked()
    expect(callsTo(spy, 'GET /api/organization/models')[0].headers.get('X-Organization-Id')).toBe(
      ORG,
    )
  })

  it('fournisseurs configurés / non configurés, sans aucune partie de clé', async () => {
    mockFetch({ 'GET /api/organization/models': json(INITIAL) })
    render(<ModelsPanel orgId={ORG} />)

    const list = await screen.findByRole('list', { name: 'Fournisseurs' })
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Anthropic : configuré',
      'Google : configuré',
      'OpenAI : non configuré',
      'Local (Ollama) : configuré',
    ])
    expect(screen.queryByText(/clé|key|sk-/i)).not.toBeInTheDocument()
  })

  it('masque un modèle retiré que personne n’autorise, et le montre à la demande (spec 046)', async () => {
    const gone = { ...GPT, status: 'retired', allowed: false } as const
    const kept = { ...GEMINI, status: 'retired', allowed: true } as const
    mockFetch({ 'GET /api/organization/models': json(rules([OPUS, kept, gone], OPUS.id)) })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    expect(allow(GEMINI.display_name)).toBeChecked()
    expect(screen.queryByText(GPT.display_name)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Afficher les modèles retirés (1)' }))
    expect(allow(GPT.display_name)).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Masquer les modèles retirés' }))
    expect(screen.queryByText(GPT.display_name)).not.toBeInTheDocument()
  })

  it('anomalie autorisé mais indisponible, modèle par défaut', async () => {
    // AC-26: the default (Gemini) was retired; the rules are unchanged.
    const retired = { ...GEMINI, status: 'retired', allowed: true, is_default: true } as const
    mockFetch({
      'GET /api/organization/models': json(
        rules([{ ...OPUS, is_default: false }, retired, { ...GPT, allowed: true }], GEMINI.id),
      ),
    })
    render(<ModelsPanel orgId={ORG} />)

    const gemini = await screen.findByRole('row', { name: /Gemini 3.5 Flash/ })
    expect(gemini).toHaveTextContent('Retiré')
    expect(gemini).toHaveTextContent('Autorisé mais indisponible, modèle par défaut')
    expect(row(/GPT-5.5/)).toHaveTextContent('Autorisé mais indisponible')
    expect(row(/GPT-5.5/)).not.toHaveTextContent('modèle par défaut')
    expect(row(/Claude Opus/)).not.toHaveTextContent('indisponible')
    // An allowed model that became unavailable may still be removed.
    expect(allow('Gemini 3.5 Flash')).toBeEnabled()
    expect(allow('GPT-5.5')).toBeEnabled()
  })

  it('case Autorisé désactivée pour un modèle non disponible pas encore autorisé', async () => {
    mockFetch({ 'GET /api/organization/models': json(INITIAL) })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    expect(allow('GPT-5.5')).toBeDisabled()
    expect(allow('GPT-5.5')).not.toBeChecked()
    expect(allow('Gemini 3.5 Flash')).toBeEnabled()
  })

  it('bouton Par défaut seulement parmi les autorisés', async () => {
    mockFetch({ 'GET /api/organization/models': json(INITIAL) })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    expect(screen.getAllByRole('radio')).toHaveLength(1)
    expect(byDefault('Gemini 3.5 Flash')).not.toBeInTheDocument()

    await userEvent.click(allow('Gemini 3.5 Flash'))

    expect(byDefault('Gemini 3.5 Flash')).toBeInTheDocument()
    expect(byDefault('Gemini 3.5 Flash')).not.toBeChecked()
    expect(byDefault('GPT-5.5')).not.toBeInTheDocument()
  })

  // Spec 038 (FR-6, AC-4).
  it('range un modèle par force parmi les autorisés, et oublie celui qui est retiré', async () => {
    const ranked: OrganizationModels = {
      ...rules([OPUS, { ...GEMINI, allowed: true }, GPT, QWEN], OPUS.id),
      ranks: { fast: GEMINI.id, balanced: null, strong: null },
    }
    const spy = mockFetch({
      'GET /api/organization/models': json(ranked),
      'PUT /api/organization/models': json(ranked),
    })
    render(<ModelsPanel orgId={ORG} />)
    const group = await screen.findByRole('group', { name: 'Choix automatique' })
    const rank = (name: string) => within(group).getByRole('combobox', { name })
    expect(rank('Rapide')).toHaveDisplayValue('Gemini 3.5 Flash')
    expect(rank('Équilibré')).toHaveDisplayValue('Modèle par défaut')
    expect(within(rank('Fort')).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Modèle par défaut',
      'Claude Opus 5.5',
      'Gemini 3.5 Flash',
    ])

    await userEvent.selectOptions(rank('Fort'), 'Claude Opus 5.5')
    await userEvent.click(allow('Gemini 3.5 Flash'))
    expect(rank('Rapide')).toHaveDisplayValue('Modèle par défaut')
    await userEvent.click(save())

    await screen.findByRole('status')
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toMatchObject({
      allowed_model_ids: [OPUS.id],
      ranks: { fast: null, balanced: null, strong: OPUS.id },
    })
  })

  it('Enregistrer envoie un seul PUT avec la liste complète', async () => {
    const after = rules(
      [{ ...OPUS, is_default: false }, { ...GEMINI, allowed: true, is_default: true }, GPT, QWEN],
      GEMINI.id,
    )
    const spy = mockFetch({
      'GET /api/organization/models': json(INITIAL),
      'PUT /api/organization/models': json(after),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })
    expect(save()).toBeDisabled()

    await userEvent.click(allow('Qwen3 1.7B (local)'))
    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(allow('Qwen3 1.7B (local)'))
    await userEvent.click(byDefault('Gemini 3.5 Flash') as HTMLElement)
    await userEvent.click(save())

    expect(await screen.findByRole('status')).toHaveTextContent('Règles enregistrées.')
    const puts = callsTo(spy, 'PUT /api/organization/models')
    expect(puts).toHaveLength(1)
    expect(puts[0].body).toEqual({
      allowed_model_ids: [OPUS.id, GEMINI.id],
      default_model_id: GEMINI.id,
      confidential_model_ids: [],
      ranks: NO_RANK,
    })
    expect(puts[0].headers.get('X-CSRF-Token')).toBe('csrf-bob')
    expect(puts[0].headers.get('X-Organization-Id')).toBe(ORG)
    // The server's answer is shown.
    expect(byDefault('Gemini 3.5 Flash')).toBeChecked()
    expect(save()).toBeDisabled()
  })

  it('contrôles côté client : au moins un modèle, défaut parmi les autorisés', async () => {
    const spy = mockFetch({
      'GET /api/organization/models': json(
        rules([OPUS, { ...GEMINI, allowed: true }, GPT, QWEN], OPUS.id),
      ),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    // The default removed without designating another one.
    await userEvent.click(allow('Claude Opus 5.5'))
    await userEvent.click(save())
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Choisissez le modèle par défaut parmi les modèles autorisés.',
    )

    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(save())
    expect(screen.getByRole('alert')).toHaveTextContent('Autorisez au moins un modèle.')

    expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(0)
  })

  it('message traduit pour model_not_available', async () => {
    const spy = mockFetch({
      'GET /api/organization/models': json(INITIAL),
      'PUT /api/organization/models': apiError(409, 'model_not_available'),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(save())

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Ce modèle n'est pas disponible : son fournisseur n'est pas configuré ou il a été retiré.",
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
    // The states are reloaded from the server, which stays the authority.
    await vi.waitFor(() => expect(callsTo(spy, 'GET /api/organization/models')).toHaveLength(2))
  })

  it('shows the error state of the screen', async () => {
    mockFetch({ 'GET /api/organization/models': apiError(403, 'permission_denied') })
    render(<ModelsPanel orgId={ORG} />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Vous n'avez pas la permission d'effectuer cette action.",
    )
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('utilisable au clavier', async () => {
    const spy = mockFetch({
      'GET /api/organization/models': json(INITIAL),
      'PUT /api/organization/models': json(INITIAL),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })
    const gemini = allow('Gemini 3.5 Flash')

    for (let i = 0; i < 10 && document.activeElement !== gemini; i++) await userEvent.tab()
    expect(gemini).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(gemini).toBeChecked()

    // A native radio group is one Tab stop (the checked radio); the arrows choose within it.
    const opus = byDefault('Claude Opus 5.5') as HTMLElement
    for (let i = 0; i < 10 && document.activeElement !== opus; i++) {
      await userEvent.tab({ shift: true })
    }
    expect(opus).toHaveFocus()
    await userEvent.keyboard('{ArrowDown}')
    const radio = byDefault('Gemini 3.5 Flash') as HTMLElement
    expect(radio).toHaveFocus()
    expect(radio).toBeChecked()

    for (let i = 0; i < 10 && document.activeElement !== save(); i++) await userEvent.tab()
    expect(save()).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    await vi.waitFor(() => expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(1))
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toEqual({
      allowed_model_ids: [OPUS.id, GEMINI.id],
      default_model_id: GEMINI.id,
      confidential_model_ids: [],
      ranks: NO_RANK,
    })
  })

  // Spec 004 (T042, RP8, RP9): the permitted models received are sent back as they are, minus a
  // model removed from the allowed ones.
  it('renvoie les modèles permis pour le confidentiel, sauf un modèle retiré', async () => {
    const received = rules(
      [OPUS, GEMINI, GPT, { ...QWEN, allowed: true, confidential: true }],
      OPUS.id,
    )
    const spy = mockFetch({
      'GET /api/organization/models': json(received),
      'PUT /api/organization/models': [json(received), json(received)],
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(save())
    await vi.waitFor(() => expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(1))
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toEqual({
      allowed_model_ids: [OPUS.id, GEMINI.id, QWEN.id],
      default_model_id: OPUS.id,
      confidential_model_ids: [QWEN.id],
      ranks: NO_RANK,
    })

    await userEvent.click(allow('Qwen3 1.7B (local)'))
    await userEvent.click(save())
    await vi.waitFor(() => expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(2))
    expect(callsTo(spy, 'PUT /api/organization/models')[1].body).toEqual({
      allowed_model_ids: [OPUS.id],
      default_model_id: OPUS.id,
      confidential_model_ids: [],
      ranks: NO_RANK,
    })
  })

  // --- Spec 004, T069: models permitted for confidential knowledge bases (FR-71, AC-67) ---

  it('colonne Permis pour les bases confidentielles, une case par modèle autorisé', async () => {
    mockFetch({
      'GET /api/organization/models': json(
        rules(
          [OPUS, GEMINI, { ...GPT, allowed: true }, { ...QWEN, allowed: true, confidential: true }],
          OPUS.id,
        ),
      ),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    expect(
      within(table()).getByRole('columnheader', { name: 'Permis pour les bases confidentielles' }),
    ).toBeInTheDocument()
    // Allowed models only (an allowed model that became unavailable included); none for Gemini.
    expect(screen.getAllByRole('checkbox', { name: /pour les bases confidentielles$/ })).toHaveLength(
      3,
    )
    expect(permit('Claude Opus 5.5')).not.toBeChecked()
    expect(permit('GPT-5.5')).not.toBeChecked()
    expect(permit('GPT-5.5')).toBeEnabled()
    expect(permit('Qwen3 1.7B (local)')).toBeChecked()
    expect(permit('Gemini 3.5 Flash')).not.toBeInTheDocument()
    // Each box is in the row of its model.
    expect(
      within(row(/Qwen3 1.7B/)).getByRole('checkbox', { name: /bases confidentielles/ }),
    ).toBe(permit('Qwen3 1.7B (local)'))

    // Allowing a model shows its box; its data goes to Google: not permitted by default.
    await userEvent.click(allow('Gemini 3.5 Flash'))
    expect(permit('Gemini 3.5 Flash')).toBeInTheDocument()
    expect(permit('Gemini 3.5 Flash')).not.toBeChecked()
  })

  it('un modèle local ajouté aux autorisés est permis d’emblée, sans avertissement', async () => {
    const spy = mockFetch({
      'GET /api/organization/models': json(INITIAL),
      'PUT /api/organization/models': json(INITIAL),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    await userEvent.click(allow('Qwen3 1.7B (local)'))
    expect(permit('Qwen3 1.7B (local)')).toBeChecked()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await userEvent.click(save())

    await vi.waitFor(() => expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(1))
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toEqual({
      allowed_model_ids: [OPUS.id, QWEN.id],
      default_model_id: OPUS.id,
      confidential_model_ids: [QWEN.id],
      ranks: NO_RANK,
    })
  })

  it('avertissement avant de permettre un modèle dont les données partent chez un fournisseur', async () => {
    const received = rules(
      [OPUS, GEMINI, GPT, { ...QWEN, allowed: true, confidential: true }],
      OPUS.id,
    )
    const spy = mockFetch({
      'GET /api/organization/models': json(received),
      'PUT /api/organization/models': json(
        rules([{ ...OPUS, confidential: true }, GEMINI, GPT, { ...QWEN, allowed: true }], OPUS.id),
      ),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    // The warning comes first: nothing is permitted until it is confirmed.
    await userEvent.click(permit('Claude Opus 5.5') as HTMLElement)
    const warning = screen.getByRole('alertdialog', {
      name: 'Permettre Claude Opus 5.5 pour les bases confidentielles',
    })
    expect(warning).toHaveTextContent(
      'Les passages des documents des bases confidentielles seront envoyés à Anthropic',
    )
    expect(warning).toHaveTextContent("Ils quitteront l'infrastructure de la plateforme.")
    expect(permit('Claude Opus 5.5')).not.toBeChecked()
    expect(save()).toBeDisabled()

    // The focus goes to the warning; Escape cancels it, and the focus goes back to the box.
    expect(warning).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(permit('Claude Opus 5.5')).toHaveFocus()

    // Cancelled: nothing changes, and the focus goes back to the box.
    await userEvent.click(permit('Claude Opus 5.5') as HTMLElement)
    await userEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Annuler' }),
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(permit('Claude Opus 5.5')).not.toBeChecked()
    expect(permit('Claude Opus 5.5')).toHaveFocus()
    expect(save()).toBeDisabled()

    // Confirmed: permitted in the draft.
    await userEvent.click(permit('Claude Opus 5.5') as HTMLElement)
    await userEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', {
        name: 'Permettre pour les bases confidentielles',
      }),
    )
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(permit('Claude Opus 5.5')).toBeChecked()
    expect(permit('Claude Opus 5.5')).toHaveFocus()

    // A model whose data stays on the platform needs no warning, either way.
    await userEvent.click(permit('Qwen3 1.7B (local)') as HTMLElement)
    expect(permit('Qwen3 1.7B (local)')).not.toBeChecked()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await userEvent.click(permit('Qwen3 1.7B (local)') as HTMLElement)
    expect(permit('Qwen3 1.7B (local)')).toBeChecked()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await userEvent.click(permit('Qwen3 1.7B (local)') as HTMLElement)
    // Withdrawing a permission needs no warning either.
    await userEvent.click(permit('Claude Opus 5.5') as HTMLElement)
    expect(permit('Claude Opus 5.5')).not.toBeChecked()
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    await userEvent.click(permit('Claude Opus 5.5') as HTMLElement)
    await userEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', {
        name: 'Permettre pour les bases confidentielles',
      }),
    )

    expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(0)
    await userEvent.click(save())
    expect(await screen.findByRole('status')).toHaveTextContent('Règles enregistrées.')
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toEqual({
      allowed_model_ids: [OPUS.id, QWEN.id],
      default_model_id: OPUS.id,
      confidential_model_ids: [OPUS.id],
      ranks: NO_RANK,
    })
    // The server's answer is shown.
    expect(permit('Claude Opus 5.5')).toBeChecked()
    expect(permit('Qwen3 1.7B (local)')).not.toBeChecked()
  })

  it('modèle retiré des autorisés : case retirée', async () => {
    const received = rules(
      [
        OPUS,
        { ...GEMINI, allowed: true, confidential: true },
        { ...GPT, allowed: true },
        { ...QWEN, allowed: true, confidential: true },
      ],
      OPUS.id,
    )
    const spy = mockFetch({
      'GET /api/organization/models': json(received),
      'PUT /api/organization/models': json(received),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(allow('Qwen3 1.7B (local)'))
    expect(permit('Gemini 3.5 Flash')).not.toBeInTheDocument()
    expect(permit('Qwen3 1.7B (local)')).not.toBeInTheDocument()

    // Allowed again: the permission was lost; only a local model is permitted again by default.
    await userEvent.click(allow('Gemini 3.5 Flash'))
    expect(permit('Gemini 3.5 Flash')).not.toBeChecked()
    await userEvent.click(allow('Qwen3 1.7B (local)'))
    expect(permit('Qwen3 1.7B (local)')).toBeChecked()

    // A pending warning goes away with the box of its model.
    await userEvent.click(permit('GPT-5.5') as HTMLElement)
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    await userEvent.click(allow('GPT-5.5'))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(permit('GPT-5.5')).not.toBeInTheDocument()

    // Removed from the allowed models, Gemini leaves the permitted ones (no 422, RP8).
    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(save())
    await vi.waitFor(() => expect(callsTo(spy, 'PUT /api/organization/models')).toHaveLength(1))
    expect(callsTo(spy, 'PUT /api/organization/models')[0].body).toEqual({
      allowed_model_ids: [OPUS.id, QWEN.id],
      default_model_id: OPUS.id,
      confidential_model_ids: [QWEN.id],
      ranks: NO_RANK,
    })
  })

  it('message propre pour invalid_model_rules', async () => {
    mockFetch({
      'GET /api/organization/models': json(INITIAL),
      'PUT /api/organization/models': apiError(422, 'invalid_model_rules'),
    })
    render(<ModelsPanel orgId={ORG} />)
    await screen.findByRole('table', { name: 'Catalogue des modèles' })

    await userEvent.click(allow('Gemini 3.5 Flash'))
    await userEvent.click(save())

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Ces règles ne sont pas valides : autorisez au moins un modèle, choisissez le modèle par défaut parmi eux, et ne permettez pour les bases confidentielles que des modèles autorisés.",
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()
  })
})
