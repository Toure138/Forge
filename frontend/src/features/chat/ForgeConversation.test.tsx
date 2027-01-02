import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type ActionCandidate,
  type ChoiceView,
  type ForgeAction,
  type Permission,
  type UsableModels,
  setCsrfToken,
} from '../../lib/api'
import { CompanyDataAllowed } from '../applications/allowed'
import { messageFor } from '../../lib/errors'
import { type Destination, ForgeNavigationProvider } from '../../lib/forgeNavigation'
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
import { LIST, REGULAR } from '../../test/regular'
import { ChatPanel } from './ChatPanel'
import { HOME_TITLE } from './ForgeConversation'

const ORG = 'org-acme'
const THREAD = '6f1c1a52-8a52-4f55-9a3e-7f1f6b1d2c11'
const CHOOSE = 'POST /api/choices'
const START = 'GET /api/forge'
const DIRECT = 'POST /api/agents/assistant/stream'
const QUESTION = 'POST /api/agents/rag/stream'
const OPENED = 'POST /api/forge/actions'
const REQUEST = 'Quel est le préavis ?'
const SECRET = { ...KB_CONTRATS, id: 'kb-secret', name: 'Salaires', level: 'confidential' as const }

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
  action: null,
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
const verifiedWith = (more: object = {}) =>
  sse(
    metadata +
      ev('final', {
        text: 'Trois mois.',
        outcome: 'answered',
        citations: [],
        message_id: '99999999-9999-4999-8999-999999999999',
        ...more,
      }) +
      ev('done'),
  )
const verified = verifiedWith()

const FOUND: ActionCandidate = {
  kind: 'workflow',
  id: 'w-1',
  name: 'Relance client',
  detail: 'Écrit une relance',
  knowledge_base_id: null,
  accepted: false,
}
const proposing = (action: Partial<ForgeAction>): ChoiceView => ({
  ...WITHOUT_BASES,
  action: { kind: 'launch', allowed: true, screen: null, candidates: [], ...action },
})

type Routes = Record<string, Handler | Handler[]>

/** The chat, open on « Forge ». */
async function open(routes: Routes, permissions: Permission[] = MEMBER_PERMISSIONS, company = false) {
  const goTo = vi.fn<(destination: Destination) => void>()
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
    'GET /api/knowledge-bases': json([KB_CONTRATS, SECRET]),
    [START]: json({ knowledge_bases: [] }),
    'GET /api/agent-guide': json({ guide: null }),
    ...routes,
  })
  render(
    <ForgeNavigationProvider value={{ offers: (screen) => screen !== 'audit', open: goTo }}>
      <CompanyDataAllowed value={company}>
        <ChatPanel orgId={ORG} permissions={permissions} forgeHome />
      </CompanyDataAllowed>
    </ForgeNavigationProvider>,
  )
  await screen.findByText(HOME_TITLE)
  return { spy, goTo }
}
const field = () => screen.getByLabelText('Message')
const chooseBase = async (name = /^Contrats/) => {
  await openAdd()
  await userEvent.click(await screen.findByRole('checkbox', { name }))
}
const send = async (text = REQUEST) => {
  await userEvent.type(field(), text)
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Envoyer' })).not.toHaveAttribute('aria-disabled', 'true'),
  )
  await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
}
const bodies = (spy: Awaited<ReturnType<typeof open>>['spy'], route: string) =>
  callsTo(spy, route).map((call) => call.body)

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('un tour par message (AC-1)', () => {
  it('deux messages, deux modes, une seule discussion', async () => {
    const { spy } = await open({
      [CHOOSE]: [json(ASKED), json(WITHOUT_BASES)],
      [QUESTION]: verified,
      [DIRECT]: answered,
    })
    await chooseBase()
    await send()
    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
    await send('Écris un mot')
    expect(await screen.findByText('Bonjour')).toBeInTheDocument()

    // The bases are sent once: then the server has them.
    expect(bodies(spy, CHOOSE)).toEqual([
      { message: REQUEST, forge: true, knowledge_base_ids: [KB_CONTRATS.id] },
      { message: 'Écris un mot', forge: true, thread_id: THREAD },
    ])
    expect(bodies(spy, QUESTION)).toEqual([
      {
        message: REQUEST,
        model_id: GEMINI_MODEL.id,
        knowledge_base_ids: [KB_CONTRATS.id],
        automatic: true,
        forge: true,
      },
    ])
    expect(bodies(spy, DIRECT)).toEqual([
      {
        message: 'Écris un mot',
        thread_id: THREAD,
        model_id: GEMINI_MODEL.id,
        automatic: true,
        forge: true,
      },
    ])
    // Both stay, in their order, each with its own mode.
    expect(screen.getByText('Trois mois.').compareDocumentPosition(screen.getByText('Bonjour'))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
    expect(screen.getByText(/^Question sur documents · Gemini/)).toBeVisible()
    expect(screen.getAllByText(/^Réponse directe · Gemini/)).toHaveLength(2) // told, and in sight
    // The keyboard stays where it was: the next question may be typed at once.
    expect(field()).toHaveFocus()
  })

  it('sans base : rien ne part, le texte revient et le choix des bases s’ouvre', async () => {
    const { spy } = await open({
      [CHOOSE]: [json({ ...ASKED, needs_bases: true }), json(ASKED)],
      [QUESTION]: verified,
    })
    await send()
    const told = 'Joignez un fichier ou choisissez une base, puis envoyez.'
    expect((await screen.findAllByText(told))[0]).toHaveAttribute('role', 'status')
    expect(field()).toHaveValue(REQUEST)
    expect(callsTo(spy, QUESTION)).toHaveLength(0)
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
    await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
  })

  it('sans base, une table de l’entreprise se prend depuis l’avis', async () => {
    await open(
      {
        [CHOOSE]: json({ ...ASKED, needs_bases: true }),
        'GET /api/data-sources': json({ sources: [] }),
      },
      MEMBER_PERMISSIONS,
      true,
    )
    await send()
    const [, notice] = await screen.findAllByText('Joignez un fichier ou choisissez une base, puis envoyez.')
    await userEvent.click(
      within(notice.parentElement as HTMLElement).getByRole('button', { name: "Données de l'entreprise" }),
    )
    expect(await screen.findByRole('dialog', { name: "Données de l'entreprise" })).toBeVisible()
  })

  it('« Changer » refait la demande dans la même discussion, au clavier (FR-13)', async () => {
    const mine: ChoiceView = {
      ...ASKED,
      rule: 'person',
      mode_by: 'person',
      model: ref(OPUS_MODEL),
      model_by: 'person',
    }
    const { spy } = await open({
      [CHOOSE]: [json(WITHOUT_BASES), json(mine)],
      [DIRECT]: answered,
      [QUESTION]: verified,
    })
    await chooseBase()
    await send()
    await screen.findByText('Bonjour')
    screen.getByRole('button', { name: 'Changer' }).focus()
    await userEvent.keyboard('{Enter}')
    const change = within(screen.getByRole('group', { name: 'Changer le mode ou le modèle' }))
    const redo = change.getByRole('button', { name: 'Refaire ainsi' })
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
      forge: true,
      thread_id: THREAD,
      mode: 'question',
      model_id: OPUS_MODEL.id,
    })
    // The model is the person's: nothing is left to Forge. The first answer stays.
    expect(bodies(spy, QUESTION)).toEqual([
      { message: REQUEST, thread_id: THREAD, model_id: OPUS_MODEL.id, forge: true },
    ])
    expect(screen.getByText('Bonjour')).toBeInTheDocument()
  })

  it('après une panne : le même message repart, ou part à un autre modèle, dans la même discussion (spec 058, AC-4)', async () => {
    const failed = sse(metadata + ev('error', { code: 'model_unavailable', message: 'x' }) + ev('done'))
    const byHand = { ...WITHOUT_BASES, model: ref(OPUS_MODEL), model_by: 'person', mode_by: 'person' }
    const { spy } = await open({
      [CHOOSE]: [json(WITHOUT_BASES), json(byHand)],
      [DIRECT]: [failed, failed, answered],
    })
    await send('Salut')
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    await waitFor(() => expect(bodies(spy, DIRECT)).toHaveLength(2))
    expect(bodies(spy, CHOOSE)).toHaveLength(1)
    await userEvent.click(await screen.findByRole('button', { name: /^Essayer avec Claude/ }))
    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'Salut' })).toHaveLength(1)
    expect(bodies(spy, CHOOSE)[1]).toMatchObject({ mode: 'direct', model_id: OPUS_MODEL.id })
    expect(bodies(spy, DIRECT)[2]).toMatchObject({ message: 'Salut', thread_id: THREAD, model_id: OPUS_MODEL.id })
  })

  const NOTION = {
    id: 's-1', name: 'Notion', host: 'mcp.example.test', level: 'standard', connection: 'connected',
    tools: [{ name: 'search', description: 'Cherche', kind: 'read' }],
  }

  it('une application nommée : un clic l’ouvre, choisie, avec le texte (spec 058, AC-6)', async () => {
    const { spy } = await open({
      'GET /api/tool-servers': json({ available: true, servers: [NOTION, { ...NOTION, id: 's-2', name: 'Été' }] }),
    })
    await userEvent.type(field(), 'quelques notions d’ete')
    expect(await screen.findByRole('button', { name: 'Utiliser Été' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Utiliser Notion' })).not.toBeInTheDocument()
    await userEvent.clear(field())
    await userEvent.type(field(), 'Cherche dans mon NOTION.')
    await userEvent.click(await screen.findByRole('button', { name: 'Utiliser Notion' }))

    expect(await screen.findByText('Application : Notion (mcp.example.test)')).toBeVisible()
    expect(field()).toHaveValue('Cherche dans mon NOTION.')
    expect(bodies(spy, CHOOSE)).toHaveLength(0)
  })

  it('sans compte connecté, rien à utiliser : « Applications » n’est pas offert ici', async () => {
    await open({
      'GET /api/tool-servers': json({ available: true, servers: [{ ...NOTION, connection: 'none' }] }),
    })
    await userEvent.type(field(), 'Notion')
    await waitFor(() => expect(screen.queryByRole('button', { name: /Notion/ })).not.toBeInTheDocument())
  })

  it('refus du choix : pourquoi, et le texte revient', async () => {
    const { spy } = await open({ [CHOOSE]: apiError(503, 'model_unavailable') })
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
    const { spy } = await open({ [CHOOSE]: () => new Promise<Response>(() => {}) })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Arrêter' }))
    expect(await screen.findByRole('button', { name: 'Envoyer' })).toBeInTheDocument()
    expect(callsTo(spy, DIRECT)).toHaveLength(0)
  })

  it('sans knowledge_bases:use : ni bases, ni mode, et rien n’est demandé', async () => {
    const permissions = MEMBER_PERMISSIONS.filter((one) => one !== 'knowledge_bases:use')
    const { spy } = await open({ [CHOOSE]: json(WITHOUT_BASES), [DIRECT]: answered }, permissions)
    expect(screen.queryByRole('button', { name: 'Outils' })).toBeNull()
    await send()
    await screen.findByText('Bonjour')
    expect(callsTo(spy, 'GET /api/knowledge-bases')).toHaveLength(0)
    expect(callsTo(spy, START)).toHaveLength(0)
    expect(bodies(spy, CHOOSE)).toEqual([{ message: REQUEST, forge: true }])
  })
})

describe('les bases (AC-3)', () => {
  it('commence avec celles de la dernière discussion', async () => {
    const last = { id: KB_CONTRATS.id, name: KB_CONTRATS.name }
    const { spy } = await open({
      [START]: json({ knowledge_bases: [last] }),
      [CHOOSE]: json(ASKED),
      [QUESTION]: verified,
    })
    expect(await screen.findByText('Bases : Contrats')).toBeInTheDocument()
    await send()
    await screen.findByText('Trois mois.')
    expect(bodies(spy, CHOOSE)).toEqual([
      { message: REQUEST, forge: true, knowledge_base_ids: [KB_CONTRATS.id] },
    ])
  })

  it('une base confidentielle demande un second geste, et la discussion le reste', async () => {
    const { spy } = await open({
      [CHOOSE]: [json(ASKED), json(WITHOUT_BASES)],
      [QUESTION]: verified,
      [DIRECT]: answered,
    })
    await chooseBase(/^Salaires/)
    const box = screen.getByRole('checkbox', { name: /^Salaires/ })
    expect(box).not.toBeChecked()
    await userEvent.click(screen.getByRole('button', { name: 'Annuler' }))
    expect(box).not.toBeChecked()
    await userEvent.click(box)
    await userEvent.click(screen.getByRole('button', { name: 'Ajouter cette base' }))
    expect(box).toBeChecked()
    await send()
    await screen.findByText('Trois mois.')

    await openAdd()
    await userEvent.click(screen.getByRole('checkbox', { name: /^Salaires/ }))
    await send('Et ensuite ?')
    await screen.findByText('Bonjour')
    expect(bodies(spy, CHOOSE)[1]).toEqual({
      message: 'Et ensuite ?',
      forge: true,
      thread_id: THREAD,
      knowledge_base_ids: [],
    })
    expect(screen.getByText(/Discussion confidentielle/)).toBeInTheDocument()
  })

  it('« Y chercher aussi » ajoute la base et redemande (FR-7)', async () => {
    const { spy } = await open({
      [START]: json({ knowledge_bases: [] }),
      [CHOOSE]: json(ASKED),
      [QUESTION]: [
        verifiedWith({
          outcome: 'not_found',
          text: 'Rien.',
          elsewhere: { id: KB_CONTRATS.id, name: 'Contrats' },
        }),
        verified,
      ],
    })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Y chercher aussi' }))
    expect(await screen.findByText('Trois mois.')).toBeInTheDocument()
    expect(bodies(spy, QUESTION)[1]).toMatchObject({ knowledge_base_ids: [KB_CONTRATS.id] })
    expect(screen.queryByRole('button', { name: 'Y chercher aussi' })).toBeNull()
  })
})

describe('la carte d’action (AC-4)', () => {
  it('lancer : rien n’est lancé, l’écran s’ouvre avec les réponses déjà dites', async () => {
    const { spy, goTo } = await open({
      [CHOOSE]: json(proposing({ candidates: [FOUND, { ...FOUND, id: 'w-2', name: 'Autre' }] })),
      [OPENED]: json({ thread_id: THREAD }, 201),
      'POST /api/forge/answers': json({ answers: ['Sahel', null] }),
    })
    await send('Lance la relance de Sahel')
    const card = await screen.findByRole('region', { name: 'Action proposée' })
    expect(within(card).getByRole('heading', { name: 'Quel workflow lancer ?' })).toHaveFocus()
    expect(goTo).not.toHaveBeenCalled()
    within(card).getByRole('button', { name: /Relance client/ }).focus()
    await userEvent.keyboard('{Enter}')
    await waitFor(() =>
      expect(goTo).toHaveBeenCalledWith({
        to: 'launch',
        workflowId: 'w-1',
        answers: ['Sahel', null],
      }),
    )
    expect(bodies(spy, OPENED)).toEqual([
      {
        message: 'Lance la relance de Sahel',
        kind: 'launch',
        target: 'workflow',
        target_id: 'w-1',
        knowledge_base_ids: [],
      },
    ])
  })

  it('sans workflow trouvé : le dit, et propose de décrire le besoin', async () => {
    const { goTo } = await open({
      [CHOOSE]: json(proposing({})),
      [OPENED]: json({ thread_id: THREAD }, 201),
    })
    await send('Lance la paie')
    expect(
      await screen.findByRole('heading', { name: 'Aucun de vos workflows ne correspond.' }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Décrire le besoin' }))
    await waitFor(() => expect(goTo).toHaveBeenCalledWith({ to: 'describe', need: 'Lance la paie' }))
  })

  it.each([
    ['refusé par le serveur', { kind: 'open_screen', allowed: false, screen: 'members' }],
    ['absent du menu', { kind: 'open_screen', allowed: true, screen: 'audit' }],
  ] as const)('un écran %s ne s’ouvre pas (FR-15)', async (_, action) => {
    await open({ [CHOOSE]: json(proposing(action)) })
    await send('Montre-moi')
    const card = await screen.findByRole('region', { name: 'Action proposée' })
    expect(within(card).getAllByRole('button').map((one) => one.textContent)).toEqual([
      'Répondre ici',
    ])
    expect(within(card).getByRole('heading')).toHaveTextContent("Vous n'avez pas accès à cet écran.")
  })

  it('« arrête le point du lundi » : la liste est là, et rien ne s’arrête seul (spec 063, AC-10)', async () => {
    const { spy, goTo } = await open({
      [CHOOSE]: json(proposing({ kind: 'open_screen', screen: 'regular_tasks' })),
      [LIST]: json([REGULAR]),
    })
    await send('Arrête le point du lundi')
    const card = await screen.findByRole('region', { name: 'Action proposée' })
    expect(within(card).getByRole('heading')).toHaveTextContent('Tâches régulières')
    expect(await within(card).findByRole('button', { name: /^Arrêter/ })).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: "Ouvrir l'écran" })).toBeNull()
    expect(callsTo(spy, `DELETE /api/regular-tasks/${REGULAR.id}`)).toHaveLength(0)
    expect(goTo).not.toHaveBeenCalled()
  })

  it('« Répondre ici » répond au lieu d’ouvrir', async () => {
    const { spy, goTo } = await open({
      [CHOOSE]: [
        json(proposing({ kind: 'open_screen', screen: 'spending' })),
        json({ ...WITHOUT_BASES, rule: 'person', mode_by: 'person' }),
      ],
      [DIRECT]: answered,
    })
    await send('Combien ai-je dépensé ?')
    await userEvent.click(await screen.findByRole('button', { name: 'Répondre ici' }))
    expect(await screen.findByText('Bonjour')).toBeInTheDocument()
    expect(bodies(spy, CHOOSE)[1]).toMatchObject({ mode: 'direct' })
    expect(goTo).not.toHaveBeenCalled()
  })

  it('un assistant partagé s’accepte une fois, puis répond sans carte', async () => {
    const agent: ActionCandidate = { ...FOUND, kind: 'agent', id: 'a-1', name: 'Juridique' }
    const ASK = 'POST /api/configured-agents/a-1/stream'
    const asking = (accepted: boolean) =>
      json(proposing({ kind: 'ask_agent', candidates: [{ ...agent, accepted }] }))
    const { spy } = await open({ [CHOOSE]: [asking(false), asking(true)], [ASK]: verified })
    await send('Demande au juridique')
    expect(callsTo(spy, ASK)).toHaveLength(0)
    await userEvent.click(await screen.findByRole('button', { name: /^Juridique/ }))
    await screen.findByText('Trois mois.')
    await send('Et encore')
    await waitFor(() => expect(callsTo(spy, ASK)).toHaveLength(2))
    expect(screen.queryByRole('region', { name: 'Action proposée' })).toBeNull()
    expect(bodies(spy, ASK)).toEqual([
      { message: 'Demande au juridique', forge: true },
      { message: 'Et encore', thread_id: THREAD, forge: true },
    ])
    expect(screen.getAllByText('Assistant partagé : Juridique')).not.toHaveLength(0)
  })

  it('un refus reste sur la carte', async () => {
    const { goTo } = await open({
      [CHOOSE]: json(proposing({ kind: 'make_workflow' })),
      [OPENED]: apiError(403, 'permission_denied'),
    })
    await send('Fais-moi un workflow')
    await userEvent.click(await screen.findByRole('button', { name: 'Décrire le besoin' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('permission_denied'))
    expect(screen.getByRole('button', { name: 'Décrire le besoin' })).toBeInTheDocument()
    expect(goTo).not.toHaveBeenCalled()
  })
})
