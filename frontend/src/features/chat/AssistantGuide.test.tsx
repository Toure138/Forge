import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type AssistantDraft,
  type AssistantGuideView,
  type ChoiceView,
  type Permission,
  setCsrfToken,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { type Destination, ForgeNavigationProvider } from '../../lib/forgeNavigation'
import { ev } from '../../test/analysis'
import { attachment, listed } from '../../test/attachments'
import { type Handler, apiError, callsTo, json, mockFetch, sse } from '../../test/fetch'
import {
  GEMINI_MODEL,
  GUEST_PERMISSIONS,
  KB_CONTRATS,
  MEMBER_PERMISSIONS,
} from '../../test/fixtures'
import { ChatPanel } from './ChatPanel'

const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const GUIDE = '/api/agent-guide'
const ASK = 'POST /api/agents/rag/stream'
const GIVE = 'POST /api/agents/rag/attachments'
const FILES = `GET /api/conversations/${THREAD}/attachments`
const FIRST = 'Que voulez-vous faire en premier ?'
const MODEL = {
  id: GEMINI_MODEL.id,
  display_name: GEMINI_MODEL.display_name,
  provider: GEMINI_MODEL.provider,
}

const DRAFT: AssistantDraft = {
  name: 'Mes ventes',
  description: 'Il additionne vos ventes payées.',
  instructions: 'Additionne les ventes payées.',
  source: 'file',
  knowledge_base_ids: [],
  suggested_questions: ['Combien ai-je vendu cette semaine ?'],
}
let revision = 0
const guide = (changes: Partial<AssistantGuideView> = {}): AssistantGuideView => ({
  id: 'guide-1',
  revision: `r${++revision}`,
  turns: [],
  can_go_back: false,
  draft: null,
  agent_id: null,
  ...changes,
})
const asked = (text: string, choices: string[], gives: 'nothing' | 'photo' = 'nothing') => ({
  question: { text, choices, gives },
  answer: null,
})
const SHOP = { ...asked(FIRST, ['Suivre mes ventes', 'Autre chose']), answer: 'Suivre mes ventes' }
const OPENED = guide({ turns: [asked(FIRST, ['Suivre mes ventes', 'Autre chose'])] })
const WHERE = guide({
  turns: [SHOP, asked('Où notez-vous vos ventes ?', ['Cahier', 'Excel'])],
  can_go_back: true,
})
const PHOTO = guide({
  turns: [SHOP, asked('Prenez une photo du cahier.', [], 'photo')],
  can_go_back: true,
})
const CARD = guide({ turns: [SHOP], draft: DRAFT, can_go_back: true })

const answered = sse(
  ev('metadata', { thread_id: THREAD, model: MODEL }) +
    ev('final', {
      text: 'Vous avez vendu 20 000 FCFA.',
      outcome: 'answered',
      citations: [],
      message_id: '99999999-9999-4999-8999-999999999999',
    }) +
    ev('done'),
)
const MAKE: ChoiceView = {
  mode: 'direct',
  agent: 'assistant',
  rule: 'no_document',
  mode_by: 'automatic',
  model: MODEL,
  model_by: 'automatic',
  max_cost_usd: 0.03,
  cost_of: 'call',
  suggested: null,
  needs_bases: false,
  action: { kind: 'make_agent', allowed: true, screen: null, candidates: [] },
}

async function open(
  routes: Record<string, Handler | Handler[]> = {},
  permissions: Permission[] = MEMBER_PERMISSIONS,
) {
  const goTo = vi.fn<(destination: Destination) => void>()
  const usable = json({
    models: [GEMINI_MODEL],
    default_model_id: GEMINI_MODEL.id,
    confidential_scope: false,
    not_permitted_for_confidential: [],
  })
  const spy = mockFetch({
    'GET /api/configured-agents': json([]),
    'GET /api/agents': json(['assistant', 'rag'].map((name) => ({ name, description: name }))),
    'GET /api/tool-servers': json({ available: false, servers: [] }),
    'GET /api/agents/assistant/models': usable,
    'GET /api/agents/rag/models': usable,
    'GET /api/knowledge-bases': json([KB_CONTRATS]),
    'GET /api/forge': json({ knowledge_bases: [] }),
    [`GET ${GUIDE}`]: json({ guide: null }),
    [`POST ${GUIDE}`]: json(OPENED, 201),
    ...routes,
  })
  render(
    <ForgeNavigationProvider value={{ offers: () => true, open: goTo }}>
      <ChatPanel orgId="org-acme" permissions={permissions} forgeHome />
    </ForgeNavigationProvider>,
  )
  await screen.findByLabelText('Message')
  return { spy, goTo }
}
const press = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }))
const say = async (text: string) => {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('créer son assistant (spec 049)', () => {
  it('la base de la dernière discussion ne s’affiche pas pendant la création', async () => {
    const last = { id: KB_CONTRATS.id, name: KB_CONTRATS.name }
    await open({ 'GET /api/forge': json({ knowledge_bases: [last] }) })
    expect(await screen.findByText('Bases : Contrats')).toBeInTheDocument()
    await press('Créer mon assistant')
    await screen.findByRole('heading', { name: FIRST })
    expect(screen.queryByText('Bases : Contrats')).not.toBeInTheDocument()
  })

  it('une question à la fois, un exemple, un essai, puis un seul assistant (AC-1, AC-5, AC-6)', async () => {
    const { spy, goTo } = await open({
      [`POST ${GUIDE}/answers`]: [json(WHERE), json(PHOTO), json(CARD)],
      [GIVE]: json(
        { conversation: { id: THREAD, model: MODEL }, attachment: attachment() },
        201,
      ),
      [FILES]: json(listed(attachment())),
      [ASK]: answered,
      [`POST ${GUIDE}/agent`]: json({ ...CARD, agent_id: 'agent-9' }),
    })
    await press('Créer mon assistant')
    await waitFor(() => expect(screen.getByRole('heading', { name: FIRST })).toHaveFocus())
    await press('Suivre mes ventes')
    expect(await screen.findByRole('heading', { name: /Où notez-vous/ })).toBeInTheDocument()
    await say('Dans un cahier') // the field answers too

    // The example is Forge's: nothing to choose, and its name says what it is.
    await press('Prendre un exemple')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Continuer' })).toHaveFocus())
    await press('Continuer')
    expect(callsTo(spy, GIVE)).toHaveLength(1)
    expect(callsTo(spy, `POST ${GUIDE}/answers`).map(({ body }) => body)).toEqual([
      { revision: OPENED.revision, answer: 'Suivre mes ventes' },
      { revision: WHERE.revision, answer: 'Dans un cahier' },
      { revision: PHOTO.revision, answer: "J'ai joint mon fichier.", conversation_id: THREAD },
    ])

    expect(await screen.findByRole('heading', { name: 'Mes ventes' })).toHaveFocus()
    for (const part of ["Ce qu'il fera", "Ce qu'il pourra consulter", "Ce qu'il vous demandera avant d'agir"]) {
      expect(screen.getByText(part)).toBeInTheDocument()
    }
    await press('Combien ai-je vendu cette semaine ?')
    expect(await screen.findByText(/20 000 FCFA/)).toBeInTheDocument()
    expect(screen.getByText('Essai : Mes ventes')).toBeInTheDocument()
    expect(callsTo(spy, ASK)[0].body).toEqual({
      message: 'Combien ai-je vendu cette semaine ?',
      thread_id: THREAD,
      guide_revision: CARD.revision,
      forge: true,
    })
    expect(callsTo(spy, `POST ${GUIDE}/agent`)).toHaveLength(0)

    await press('Créer mon assistant')
    await waitFor(() => expect(goTo).toHaveBeenCalledExactlyOnceWith({ to: 'assistant', id: 'agent-9' }))
  })

  it('« Autre chose » et une demande libre passent par le champ (FR-1)', async () => {
    const { spy } = await open({
      'POST /api/choices': json(MAKE),
      [`POST ${GUIDE}`]: [json(OPENED, 201), json(CARD, 201)],
      [`DELETE ${GUIDE}`]: () => Promise.resolve(new Response(null, { status: 204 })),
    })
    await press('Créer mon assistant')
    await press('Autre chose')
    expect(screen.getByPlaceholderText('Votre réponse…')).toHaveFocus()
    await press('Annuler')
    await waitFor(() => expect(screen.getByPlaceholderText('Par exemple, je veux suivre mes ventes')).toBeInTheDocument())

    await say('Je veux un assistant pour mes ventes')
    expect(await screen.findByRole('heading', { name: 'Mes ventes' })).toBeInTheDocument()
    expect(callsTo(spy, `POST ${GUIDE}`).at(-1)?.body).toEqual({
      request: 'Je veux un assistant pour mes ventes',
    })
  })

  it('reprend où il en était ; en commencer un autre se confirme (AC-3)', async () => {
    const { spy } = await open({
      [`GET ${GUIDE}`]: json({ guide: CARD }),
      [`POST ${GUIDE}/back`]: json(PHOTO),
    })
    await press('Créer mon assistant')
    expect(await screen.findByText(/pas terminé/)).toHaveTextContent('Mes ventes')
    expect(callsTo(spy, `POST ${GUIDE}`)).toHaveLength(0)
    await press('Le reprendre')
    await press('Revenir')
    expect(await screen.findByRole('heading', { name: /photo du cahier/ })).toBeInTheDocument()

    // Spec 050 (FR-7): put away, never taken away.
    await press('Finir plus tard')
    expect(screen.queryByRole('heading', { name: /photo du cahier/ })).not.toBeInTheDocument()
    expect(callsTo(spy, `DELETE ${GUIDE}`)).toHaveLength(0)
    await press(/^Reprendre/)
    expect(await screen.findByRole('heading', { name: /photo du cahier/ })).toBeInTheDocument()
  })

  it('un modèle en panne : la même réponse repart, avec un autre modèle, qui sert ensuite (spec 058, AC-10)', async () => {
    const { spy } = await open({
      [`POST ${GUIDE}`]: json(OPENED, 201),
      [`POST ${GUIDE}/answers`]: [apiError(503, 'model_unavailable'), json(PHOTO), json(CARD)],
    })
    await press('Créer mon assistant')
    await press('Suivre mes ventes')
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('model_unavailable'))
    await press(/^Essayer avec/)
    expect(await screen.findByRole('heading', { name: /photo du cahier/ })).toBeInTheDocument()
    await press('Je ne sais pas')
    await screen.findByRole('heading', { name: 'Mes ventes' })
    const sent = callsTo(spy, `POST ${GUIDE}/answers`).map((call) => call.body as { answer: string; model_id?: string })
    expect(sent.map((one) => one.answer)).toEqual(['Suivre mes ventes', 'Suivre mes ventes', 'Je ne sais pas'])
    expect(sent[0].model_id).toBeUndefined()
    expect(sent[1].model_id).toBeTruthy()
    expect(sent[2].model_id).toBe(sent[1].model_id)
  })

  it('une demande écrite qui échoue le dit, et se renvoie (spec 058, AC-10)', async () => {
    await open({
      'POST /api/choices': json(MAKE),
      [`POST ${GUIDE}`]: [apiError(503, 'model_unavailable'), json(WHERE, 201)],
    })
    await say('Je veux un assistant pour mes ventes')
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('model_unavailable'))
    await press('Réessayer')
    expect(await screen.findByRole('region', { name: 'Création de votre assistant' })).toBeInTheDocument()
  })

  it('la fiche se modifie ; un refus garde la saisie (AC-4)', async () => {
    const { spy } = await open({
      [`GET ${GUIDE}`]: json({ guide: CARD }),
      [`PUT ${GUIDE}/draft`]: [
        apiError(503, 'guide_failed'),
        json({ ...CARD, revision: 'r-new', draft: { ...DRAFT, name: 'Ma boutique' } }),
      ],
    })
    await press(/^Reprendre/)
    await press('Modifier')
    const form = within(screen.getByRole('form', { name: "Modifier l'assistant" }))
    await userEvent.clear(form.getByLabelText('Nom'))
    await userEvent.type(form.getByLabelText('Nom'), 'Ma boutique')
    await userEvent.click(form.getByRole('button', { name: 'Enregistrer' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('guide_failed'))
    expect(form.getByLabelText('Nom')).toHaveValue('Ma boutique')
    await userEvent.click(form.getByRole('button', { name: 'Enregistrer' }))
    expect(await screen.findByRole('heading', { name: 'Ma boutique' })).toBeInTheDocument()
    expect(callsTo(spy, `PUT ${GUIDE}/draft`)[0].body).toEqual({
      revision: CARD.revision,
      draft: { ...DRAFT, name: 'Ma boutique' },
    })
  })

  it('« Fais-en un assistant » n’envoie que la réponse visée, jamais son texte (AC-8)', async () => {
    const { spy } = await open({
      'POST /api/choices': json({ ...MAKE, mode: 'question', agent: 'rag', action: null }),
      [ASK]: answered,
      [`POST ${GUIDE}`]: json(CARD, 201),
    })
    await say('Combien ai-je vendu ?')
    await press('Fais-en un assistant')
    expect(await screen.findByRole('heading', { name: 'Mes ventes' })).toBeInTheDocument()
    expect(callsTo(spy, `POST ${GUIDE}`)[0].body).toEqual({
      message_id: '99999999-9999-4999-8999-999999999999',
      conversation_id: THREAD,
    })
  })

  it('sans le droit de créer : rien n’est proposé ni demandé (AC-9)', async () => {
    const { spy } = await open({}, [
      ...GUEST_PERMISSIONS,
      'agents:use',
      'knowledge_bases:use',
    ])
    expect(screen.queryByRole('button', { name: 'Créer mon assistant' })).not.toBeInTheDocument()
    expect(callsTo(spy, `GET ${GUIDE}`)).toHaveLength(0)
  })
})
