import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type Citation,
  type ConfiguredAgentSummary,
  type RagFinal,
  type UsableModels,
  setCsrfToken,
} from '../../lib/api'
import { openAdd } from '../../test/composer'
import { ANSWER_CUT, messageFor } from '../../lib/errors'
import { FIVE_SOURCES, THREAD as THREAD_OF_FILES } from '../../test/analysis'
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
import { added, attachment, listed, pdf } from '../../test/attachments'
import { type Handler, apiError, calls, callsTo, json, mockFetch, sse } from '../../test/fetch'
import {
  AGENT_JURIDIQUE,
  GEMINI_MODEL,
  GUEST_PERMISSIONS,
  HOSTILE_NAME,
  KB_CONTRATS,
  MEMBER_PERMISSIONS,
  OPUS_MODEL,
  QWEN_MODEL,
  USABLE_DEFAULT_ONLY,
  refusedByLimit,
} from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const ORG = 'org-acme'
const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const MSG_ID = '0b9d2f5e-3c1a-4d7e-9f00-1a2b3c4d5e6f'
const LIST = 'GET /api/configured-agents'
const modelsOf = (id: string) => `GET /api/configured-agents/${id}/models`
const streamOf = (id: string) => `POST /api/configured-agents/${id}/stream`
const MODELS = modelsOf(AGENT_JURIDIQUE.id)
const STREAM = streamOf(AGENT_JURIDIQUE.id)
const CITATION_ROUTE = `GET /api/conversations/${THREAD}/messages/${MSG_ID}/citations/1`
const PARTIAL =
  "Vous n'avez pas accès à 1 des 2 bases de cet assistant. Les réponses ne portent que sur celles que vous pouvez lire."
const GONE = "Cet assistant n'est plus disponible."
const NO_BASE = "Vous n'avez accès à aucune base de cet assistant"

const CITATION: Citation = {
  n: 1,
  chunk_id: 'a1b2c3d4-0000-4000-8000-000000000001',
  document_id: 'doc-nord',
  document_name: 'Contrat Nord.pdf',
  knowledge_base_id: KB_CONTRATS.id,
  knowledge_base_name: KB_CONTRATS.name,
  address: { location_kind: 'page', page_start: 4, page_end: 4, heading_path: ['Article 9'] },
  text: 'Le préavis est de trois mois.',
  drive_path: null,
}
const ev = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
const answered = (notice = '', truncated = false, changes: Partial<RagFinal> = {}) =>
  sse(
    ev('metadata', {
      thread_id: THREAD,
      model: { id: OPUS_MODEL.id, display_name: OPUS_MODEL.display_name, provider: 'anthropic' },
    }) +
      notice +
      ev('step', { name: 'generation' }) +
      ev('final', {
        text: 'Trois mois [1].',
        outcome: 'answered',
        citations: [CITATION],
        message_id: MSG_ID,
        truncated,
        ...changes,
      }) +
      ev('done', {}),
  )

const agent = (changes: Partial<ConfiguredAgentSummary> = {}): ConfiguredAgentSummary => ({
  ...AGENT_JURIDIQUE,
  ...changes,
})

/** Eve's backend: the agents shared with her, then Forge's own. */
function backend(
  agents: readonly ConfiguredAgentSummary[],
  routes: Record<string, Handler | Handler[]> = {},
) {
  return mockFetch({
    [LIST]: json(agents),
    'GET /api/agents': json([
      { name: 'assistant', description: 'General assistant' },
      { name: 'rag', description: 'Answers from your documents' },
    ]),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': json(USABLE_DEFAULT_ONLY),
    [MODELS]: json(USABLE_DEFAULT_ONLY),
    ...routes,
  })
}

const picker = () => screen.findByRole('combobox', { name: 'Assistant' })

async function openAgent(id: string = AGENT_JURIDIQUE.id) {
  render(<ChatPanel orgId={ORG} permissions={MEMBER_PERMISSIONS} />)
  await userEvent.selectOptions(await picker(), id)
}

const sendButton = () => screen.getByRole('button', { name: 'Envoyer' })

async function send(text: string) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await vi.waitFor(() => expect(sendButton()).toBeEnabled())
  await userEvent.click(sendButton())
}

beforeEach(() => setCsrfToken('csrf-eve'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('discussion avec un assistant configuré', () => {
  it("deux groupes d'assistants, l'assistant reste l'assistant de départ", async () => {
    const mine = agent({ id: 'ag-mine', name: 'Paie', owner_name: 'Eve', is_owner: true })
    const orphan = agent({ id: 'ag-orphan', name: 'Achats', owner_name: null })
    backend([orphan, agent(), mine])
    render(<ChatPanel orgId={ORG} permissions={MEMBER_PERMISSIONS} />)

    expect(await picker()).toHaveValue('assistant')
    const options = (group: string) =>
      within(screen.getByRole('group', { name: group }))
        .getAllByRole('option')
        .map((o) => o.textContent)
    expect(options('Assistants partagés')).toEqual([
      'Achats',
      'Juridique · Alice',
      'Paie · votre assistant',
    ])
    expect(options('Assistants intégrés')).toEqual(['Forge', 'Assistant', 'Documents'])
  })

  it('une question sans choisir de base, puis la suite de la conversation', async () => {
    const spy = backend([agent({ readable_knowledge_bases: 2 })], { [STREAM]: answered() })
    await openAgent()

    expect(screen.getByText("Assistant d'Alice")).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Posez une question à «\u00a0Juridique\u00a0»' })).toBeVisible()
    expect(screen.getByText(AGENT_JURIDIQUE.description)).toBeInTheDocument()
    expect(screen.getByText('Vous seul pouvez lire cette conversation.')).toBeInTheDocument()
    expect(screen.queryByText(/Vous n'avez pas accès/)).not.toBeInTheDocument()
    await send('Quel préavis ?')
    await screen.findByText(/Trois mois/)
    await send('Et pour le Sud ?')
    await vi.waitFor(() => expect(callsTo(spy, STREAM)).toHaveLength(2))

    // The bases come from the agent: neither asked for nor sent.
    expect(callsTo(spy, STREAM).map((c) => c.body)).toEqual([
      { message: 'Quel préavis ?', model_id: OPUS_MODEL.id },
      { message: 'Et pour le Sud ?', thread_id: THREAD },
    ])
    expect(calls(spy).filter((c) => c.path.startsWith('/api/knowledge-bases'))).toEqual([])
    expect(screen.getByText('Modèle : Claude Opus 5.5 · Anthropic')).toBeInTheDocument()
    expect(screen.getByText('Vous seul pouvez lire cette conversation.')).toBeInTheDocument()
  })

  it('questions suggérées : du texte, copié dans le champ, jamais envoyé seul (spec 015, AC-13)', async () => {
    const spy = backend([agent({ suggested_questions: [HOSTILE_NAME, 'Quel préavis ?'] })], {
      [STREAM]: answered(),
    })
    await openAgent()
    const field = screen.getByLabelText('Message')
    await userEvent.click(await screen.findByRole('button', { name: HOSTILE_NAME }))
    expect(field).toHaveValue(HOSTILE_NAME)
    expect(field).toHaveFocus()
    expect(document.querySelector('script, img')).toBeNull()

    // Another one takes its place, but never that of what the person typed.
    await userEvent.click(screen.getByRole('button', { name: 'Quel préavis ?' }))
    expect(field).toHaveValue('Quel préavis ?')
    await userEvent.type(field, ' Merci.')
    await userEvent.click(screen.getByRole('button', { name: 'Quel préavis ?' }))
    expect(field).toHaveValue('Quel préavis ? Merci. Quel préavis ?')
    expect(callsTo(spy, STREAM)).toHaveLength(0)

    await userEvent.clear(field)
    await send('Autre sujet')
    await screen.findByText(/Trois mois/)
    expect(callsTo(spy, STREAM)[0].body).toEqual({ message: 'Autre sujet', model_id: OPUS_MODEL.id })
    expect(screen.queryByRole('list', { name: 'Questions suggérées' })).not.toBeInTheDocument()
  })

  it('accès partiel : deux nombres, avant et après la réponse, jamais un nom de base', async () => {
    // AC-7: were the server to leak the name of the base, the screen would not show it.
    const leaky = { ...agent(), knowledge_bases: [{ id: 'kb-rh', name: 'Base RH' }] }
    const notice = ev('notice', {
      code: 'partial_access',
      readable: 1,
      total: 2,
      missing: ['Base RH'],
    })
    backend([leaky], { [STREAM]: answered(notice) })
    await openAgent()

    expect(await screen.findByText(PARTIAL)).toBeInTheDocument()
    await send('Quel préavis ?')
    await screen.findByText(/Trois mois/)

    expect(screen.getAllByText(PARTIAL)).toHaveLength(1)
    // Those of a conversation of the agent `rag`, whose access was lost since: not these words.
    expect(screen.queryByText(/n'avez plus accès/)).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/Base RH|kb-rh/)
  })

  it.each([
    [
      'propriétaire nommé',
      { owner_name: 'Alice' },
      "Contactez Alice, propriétaire de l'assistant, pour demander un accès.",
    ],
    [
      'sans propriétaire',
      { owner_name: null },
      "Cet assistant n'a plus de propriétaire. Contactez un administrateur de votre organisation pour demander un accès.",
    ],
    [
      'mon assistant',
      { owner_name: 'Eve', is_owner: true },
      "Cet assistant est à vous : demandez un accès à l'une de ses bases, ou choisissez-lui d'autres bases.",
    ],
  ])('aucune base lisible : envoi bloqué, qui contacter [%s]', async (_case, owner, contact) => {
    // AC-8.
    const spy = backend([agent({ readable_knowledge_bases: 0, ...owner })])
    await openAgent()

    expect(screen.getByRole('heading', { name: NO_BASE })).toBeInTheDocument()
    expect(screen.getByText(contact)).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Envoyer' })).not.toBeInTheDocument()
    // Neither how many bases, nor any request for this agent.
    expect(screen.getByRole('heading', { name: NO_BASE }).parentElement).not.toHaveTextContent(/2/)
    expect(callsTo(spy, MODELS)).toHaveLength(0)
  })

  it('un assistant sans aucune base demande un fichier avant tout message (spec 049)', async () => {
    backend([agent({ readable_knowledge_bases: 0, total_knowledge_bases: 0 })], {
      [MODELS]: json(USABLE_DEFAULT_ONLY),
    })
    await openAgent()

    expect(screen.queryByRole('heading', { name: NO_BASE })).not.toBeInTheDocument()
    expect(screen.getByText('Joindre un fichier')).toBeInTheDocument()
    await userEvent.type(screen.getByPlaceholderText('Joignez votre fichier…'), 'Combien ?')
    expect(screen.getByRole('button', { name: 'Envoyer' })).toBeDisabled()
  })

  it('accès perdu depuis la liste : même explication, avant ou pendant la conversation', async () => {
    const refused = apiError(409, 'no_readable_agent_knowledge_base')
    backend([agent()], { [MODELS]: [refused, json(USABLE_DEFAULT_ONLY)], [STREAM]: refused })
    await openAgent()

    expect(await screen.findByRole('heading', { name: NO_BASE })).toBeInTheDocument()
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument()

    // Open again: the models are asked again. Access given back, then lost before the message.
    await userEvent.selectOptions(await picker(), 'assistant')
    await userEvent.selectOptions(await picker(), AGENT_JURIDIQUE.id)
    await send('Quel préavis ?')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${NO_BASE}. Contactez Alice, propriétaire de l'assistant, pour demander un accès.`,
    )
  })

  it("défaut inutilisable : rien de présélectionné, même s'il ne reste qu'un modèle", async () => {
    // AC-12: Alice reads the confidential base; the agent's default is not permitted for it.
    const confidential: UsableModels = {
      models: [QWEN_MODEL],
      default_model_id: null,
      confidential_scope: true,
      not_permitted_for_confidential: [GEMINI_MODEL],
    }
    const spy = backend([agent()], { [MODELS]: json(confidential), [STREAM]: answered() })
    await openAgent()

    const models = await screen.findByRole('combobox', { name: 'Modèle' })
    expect(models).toHaveValue('')
    expect(
      screen.getByText(
        "Le modèle prévu pour cet assistant n'est pas utilisable. Choisissez un modèle pour commencer.",
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/^Gemini 3.5 Flash n'est pas permis/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Message'), 'Quel préavis ?{Enter}')
    expect(sendButton()).toBeDisabled()
    expect(callsTo(spy, STREAM)).toHaveLength(0)

    await userEvent.selectOptions(models, QWEN_MODEL.id)
    // The choice stays a choice: the focus is not lost.
    expect(screen.getByRole('combobox', { name: 'Modèle' })).toHaveValue(QWEN_MODEL.id)
    await userEvent.click(sendButton())
    await screen.findByText(/Trois mois/)
    expect(callsTo(spy, STREAM)[0].body).toEqual({
      message: 'Quel préavis ?',
      model_id: QWEN_MODEL.id,
    })
  })

  it("assistant retiré : le message suivant le dit, l'envoi s'arrête, la source s'ouvre encore", async () => {
    // AC-19: unshared or deleted, the same answer.
    const spy = backend([], {
      [LIST]: [json([agent()]), json([])],
      [STREAM]: [answered(), apiError(404, 'agent_not_found')],
      [CITATION_ROUTE]: json({ status: 'available', citation: CITATION }),
    })
    await openAgent()
    await send('Quel préavis ?')
    await screen.findByText(/Trois mois/)

    await send('Et pour le Sud ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(GONE)
    await userEvent.type(screen.getByLabelText('Message'), 'Encore ?{Enter}')
    expect(sendButton()).toBeDisabled()
    expect(callsTo(spy, STREAM)).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'Ouvrir la source 1' }))
    expect(await screen.findByText(CITATION.text)).toBeInTheDocument()

    // « Nouveau » asks for the agents again: this one is gone, the focus is not lost with it.
    await userEvent.click(screen.getByRole('button', { name: 'Nouveau' }))
    await vi.waitFor(async () => expect(await picker()).toHaveValue('assistant'))
    expect(await picker()).toHaveFocus()
    expect(screen.queryByRole('option', { name: /Juridique/ })).not.toBeInTheDocument()
  })

  it('Voir en graphique, pour un Invité aussi (spec 027, AC-1)', async () => {
    mockFetch({
      [LIST]: json([agent()]),
      [MODELS]: json(USABLE_DEFAULT_ONLY),
      [STREAM]: answered('', false, { text: CHARTED, blocks: CHARTED_BLOCKS }),
    })
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)
    await screen.findByLabelText('Message')
    await send('Quels loyers ?')
    await expectChart(document.body)
  })

  it('« Répondre avec un tableau », pour Dave aussi (spec 027, AC-8)', async () => {
    const spy = mockFetch({
      [LIST]: json([agent()]),
      [MODELS]: json(USABLE_DEFAULT_ONLY),
      [STREAM]: [answered(), answered()],
    })
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)
    await openAdd()
    await userEvent.click(screen.getByRole('button', { name: 'Répondre avec un tableau' }))
    await send('Quels loyers ?')
    await screen.findByText(/Trois mois/)
    await send('Et ensuite ?')
    await vi.waitFor(() => expect(callsTo(spy, STREAM)).toHaveLength(2))
    expect(callsTo(spy, STREAM).map((c) => c.body)).toEqual([
      { message: 'Quels loyers ?', model_id: OPUS_MODEL.id, as_table: true },
      { message: 'Et ensuite ?', thread_id: THREAD },
    ])
  })

  it('Sources (5), liste fermée ; Invité : aucun nom, aucune place vide', async () => {
    // Spec 026, AC-4: Dave gets no name of a base from the server, nor the original of a document.
    const unnamed = FIVE_SOURCES.map((source) => ({ ...source, knowledge_base_name: null }))
    mockFetch({
      [LIST]: json([agent()]),
      [MODELS]: json(USABLE_DEFAULT_ONLY),
      [STREAM]: answered('', false, { citations: unnamed }),
      [CITATION_ROUTE]: json({
        status: 'available',
        citation: { ...CITATION, knowledge_base_name: null },
      }),
    })
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)
    await screen.findByLabelText('Message')
    await send('Quel préavis ?')
    await screen.findByText(/Trois mois/)
    expectClosedSources(document.body)

    const nothingEmpty = (region: HTMLElement) => {
      expect(region).not.toHaveTextContent(/Base|null/)
      for (const text of region.querySelectorAll('p')) expect(text).not.toBeEmptyDOMElement()
    }
    await userEvent.click(screen.getByRole('button', { name: 'Sources (5)' }))
    const list = screen.getByRole('region', { name: 'Sources (5)' })
    expect(list).toHaveTextContent('Contrat Nord.pdf')
    nothingEmpty(list)
    await userEvent.click(within(list).getByRole('button', { name: /^Source 1/ }))
    await screen.findByText(CITATION.text)
    nothingEmpty(screen.getByRole('region', { name: 'Source 1' }))
    expect(screen.queryByRole('button', { name: "Télécharger l'original" })).not.toBeInTheDocument()
  })

  it('même affichage ; question, passage et nom en texte brut (spec 025, AC-1)', async () => {
    const citation = { ...CITATION, document_name: RAW, text: RAW }
    backend([agent({ name: RAW })], {
      [STREAM]: answered('', false, { text: FORMED, citations: [citation] }),
      [CITATION_ROUTE]: json({ status: 'available', citation }),
    })
    await openAgent()
    expect(screen.getByRole('heading', { name: `Posez une question à «\u00a0${RAW}\u00a0»` })).toBeVisible()
    await send(RAW_TYPED)

    const marker = await screen.findByRole('button', { name: 'Ouvrir la source 1' })
    expectFormed(document.body)
    expect(screen.getByRole('heading', { name: RAW })).toBeInTheDocument()
    await userEvent.click(marker)
    const passage = await screen.findByRole('region', { name: 'Source 1' })
    // The name of the document, then the passage.
    expect(await within(passage).findAllByText(RAW)).toHaveLength(2)
  })

  it('textes piégés en texte brut ; deux assistants du même nom restent distincts', async () => {
    const twin = agent({ id: 'ag-twin', name: HOSTILE_NAME, owner_name: HOSTILE_NAME })
    const spy = backend(
      [agent({ name: HOSTILE_NAME }), { ...twin, description: HOSTILE_NAME }],
      { [modelsOf(twin.id)]: json(USABLE_DEFAULT_ONLY), [streamOf(twin.id)]: answered() },
    )
    await openAgent(twin.id)

    expect(await picker()).toHaveValue(twin.id)
    expect(
      screen.getByRole('heading', { name: `Posez une question à «\u00a0${HOSTILE_NAME}\u00a0»` }),
    ).toBeInTheDocument()
    expect(screen.getByText(`Assistant de ${HOSTILE_NAME}`)).toBeInTheDocument()
    await send('Quel préavis ?')
    await screen.findByText(/Trois mois/)
    expect(callsTo(spy, streamOf(twin.id))).toHaveLength(1)
    expect(callsTo(spy, STREAM)).toHaveLength(0)
    expect(document.querySelector('img, a, script')).toBeNull()
  })

  it('les assistants partagés seuls refusés : les assistants intégrés restent', async () => {
    backend([], { [LIST]: apiError(403, 'permission_denied') })
    render(<ChatPanel orgId={ORG} permissions={MEMBER_PERMISSIONS} />)

    expect(await picker()).toHaveValue('assistant')
    expect(screen.queryByRole('group', { name: 'Assistants partagés' })).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it("limite de l'organisation : le refus, la question gardée, puis une réponse coupée", async () => {
    const spending = {
      limit: 'organization',
      renews_on: '2027-02-01',
      free_model_available: false,
      needed_usd: null,
      available_usd: null,
    } as const
    backend([agent()], { [STREAM]: [refusedByLimit(spending), answered('', true)] })
    await openAgent()
    await send('Quel préavis ?')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      messageFor('spending_limit_reached', { spending }),
    )
    expect(screen.getByLabelText('Message')).toHaveValue('Quel préavis ?')
    await userEvent.click(sendButton())
    expect(await screen.findByText(ANSWER_CUT)).toHaveAttribute('role', 'status')
    expect(screen.getByText(/Trois mois/)).toBeInTheDocument()
  })
})

describe('fichiers joints (spec 017, FR-3)', () => {
  it('joindre à Juridique : la conversation est créée avec son modèle, sans choisir de base', async () => {
    const path = `POST /api/configured-agents/${AGENT_JURIDIQUE.id}/attachments`
    const spy = backend([agent()], {
      [path]: json(added(), 201),
      [`GET /api/conversations/${THREAD_OF_FILES}/attachments`]: json(listed(attachment())),
    })
    await openAgent()
    await openAdd()
    await userEvent.upload(screen.getByLabelText('Joindre un fichier'), pdf())
    await userEvent.click(screen.getByRole('button', { name: 'Standard' }))
    expect(await screen.findByRole('list', { name: 'Fichiers joints' })).toHaveTextContent('Prêt')
    expect(callsTo(spy, path)[0].query.get('model_id')).toBe(OPUS_MODEL.id)
    expect(callsTo(spy, MODELS).map((c) => c.query.get('confidential_attachment'))).toContain('false')
  })

  it('un Invité pose des questions sans pouvoir joindre (FR-26)', async () => {
    backend([agent()])
    render(<ChatPanel orgId={ORG} permissions={GUEST_PERMISSIONS} />)
    await openAdd()
    expect(screen.queryByLabelText('Joindre un fichier')).toBeNull()
  })
})
