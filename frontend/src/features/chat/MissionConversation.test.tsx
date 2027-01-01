import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type CatalogModel,
  type ConversationView,
  type MissionView,
  type Permission,
  type UsableModels,
  setCsrfToken,
} from '../../lib/api'
import { MISSION_PROBLEM_MESSAGES, messageFor } from '../../lib/errors'
import { CANNOT_MAKE_ASSISTANT, SIMPLE_REQUEST } from '../../lib/missions'
import { MESSAGE, NORD, PLAN, SOURCE, THREAD, controlledStream, ev } from '../../test/analysis'
import { type Handler, apiError, callsTo, json, mockFetch, noContent, sse } from '../../test/fetch'
import {
  GEMINI_MODEL,
  HOSTILE_NAME,
  KB_CONTRATS,
  MEMBER_PERMISSIONS,
  MY_LIMIT_REACHED,
  refusedByLimit,
} from '../../test/fixtures'
import {
  APPROVE,
  ASKING,
  COSTS,
  FOLLOW,
  FINAL,
  GET,
  IMPOSSIBLE,
  METADATA,
  MISSION,
  PENDING,
  PREPARE,
  REFUSE,
  SIMPLE,
  STOP,
  TASKS,
  done,
  failing,
  prepared,
  step,
} from '../../test/mission'
import { LIST, MONDAY, REGULAR } from '../../test/regular'
import { ForgeNavigationProvider } from '../../lib/forgeNavigation'
import { SaveAsMethodProvider } from '../../lib/methodNavigation'
import { ChatPanel } from './ChatPanel'
import { DraftMemoryContext, createDraftMemory } from './chatDraft'
import { HistoryConversation } from './HistoryConversation'

const ORG = 'org-acme'
const GEMINI: CatalogModel = {
  ...GEMINI_MODEL,
  id: PLAN.model.id,
  display_name: PLAN.model.display_name,
  pricing: 'per_token',
  cost: { input_usd_per_mtok: 0.5, output_usd_per_mtok: 3 },
}
const USABLE: UsableModels = {
  models: [GEMINI],
  default_model_id: GEMINI.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
}
const REQUEST = 'Compare nos contrats'
type Routes = Record<string, Handler | Handler[]>

const ROUTES: Routes = {
  'GET /api/configured-agents': json([]),
  'GET /api/agents': json([
    { name: 'assistant', description: 'General assistant' },
    { name: 'mission', description: 'Runs a plan of tasks' },
    { name: 'rag', description: 'Answers from your documents' },
  ]),
  'GET /api/tool-servers': json({ available: false, servers: [] }),
  'GET /api/agents/assistant/models': json(USABLE),
  'GET /api/agents/mission/models': json(USABLE),
  'GET /api/agents/rag/models': json(USABLE),
  'GET /api/knowledge-bases': json([KB_CONTRATS]),
  [COSTS]: json([
    { model_id: GEMINI.id, max_cost_usd: 0.02, automatic: false },
    { model_id: 'strong', max_cost_usd: 0.4, automatic: true },
  ]),
}

/** Carole's chat, open on « Mission » with « Contrats » chosen. */
async function open(routes: Routes, permissions: Permission[] = MEMBER_PERMISSIONS) {
  const spy = mockFetch({ ...ROUTES, ...routes })
  render(<ChatPanel orgId={ORG} permissions={permissions} />)
  await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'Mission')
  await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
  await screen.findByText(GEMINI.display_name)
  return spy
}

async function send(text = REQUEST) {
  await userEvent.type(screen.getByLabelText('Message'), text)
  await userEvent.click(screen.getByRole('button', { name: 'Envoyer' }))
}

const approveButton = () => screen.findByRole('button', { name: 'Approuver et lancer' })
const plan = () => screen.queryByRole('region', { name: 'Plan à approuver' })
const result = () => screen.findByRole('region', { name: /^Résultat/ })
const taskLines = (list: HTMLElement) =>
  within(list)
    .getAllByRole('listitem')
    .map((item) => item.textContent)

beforeEach(() => {
  setCsrfToken('csrf-carole')
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-29T12:00:00Z') })
})
afterEach(() => {
  setCsrfToken(null)
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('Mission : demande et plan', () => {
  it('le coût de la préparation avant l’envoi, puis tout ce que l’accord engage', async () => {
    const spy = await open({ [PREPARE]: prepared(), [APPROVE]: done() })
    expect(await screen.findByText('Préparation du plan : 0,02 $ au plus')).toBeInTheDocument()
    await send()

    expect(await screen.findByRole('heading', { name: 'Plan à approuver' })).toHaveFocus()
    expect(callsTo(spy, PREPARE)[0].body).toEqual({
      message: REQUEST,
      model_id: GEMINI.id,
      knowledge_base_ids: [KB_CONTRATS.id],
    })
    const card = within(screen.getByRole('region', { name: 'Plan à approuver' }))
    for (const [term, value] of [
      ['Objectif', 'Comparer les contrats'],
      ['Résultat rendu', 'Un tableau'],
      ['Contraintes', 'En français'],
      ['Supposé', 'Les contrats en cours seulement'],
      ['Bases', 'Contrats'],
      ['Modèle', 'Gemini 3.8 Flash'],
      ['Limites', '8 documents, 30 minutes'],
      ['Coût', '1,25 $ au plus'],
    ]) {
      expect(card.getByText(term, { selector: 'dt' }).parentElement).toHaveTextContent(value)
    }
    expect(card.queryByText('Manque')).toBeNull()
    expect(card.getByRole('list', { name: 'Forge ne sait pas encore' })).toHaveTextContent(
      'Envoyer le tableau par courriel',
    )
    expect(taskLines(card.getByRole('list', { name: 'Attendu' }))).toEqual([
      'Les préavis comparés (tableau)',
      'Le montant des pénalités',
    ])
    // FR-28: an ordered list, where each task names those it waits for.
    const tasks = card.getByRole('list', { name: 'Tâches du plan' })
    expect(tasks.tagName).toBe('OL')
    const lines = taskLines(tasks)
    expect(lines[0]).toContain('1.Trouver les contrats')
    expect(lines[0]).toContain('Chercher · Contrats · 8 documents au plus · 90 derniers jours')
    expect(lines[1]).toContain('Lire · attend : 1')
    expect(lines[3]).toContain('Rédiger · attend : 2, 3')

    expect(callsTo(spy, APPROVE)).toHaveLength(0)
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE).map((c) => c.body)).toEqual([{ offer: 'empreinte-1' }])
  })

  it('des questions : la réponse part dans la même conversation', async () => {
    const spy = await open({ [PREPARE]: [prepared(ASKING), prepared()] })
    await send()
    const questions = await screen.findByRole('list', { name: 'Questions de Forge' })
    expect(taskLines(questions)).toEqual(ASKING.questions)
    expect(screen.queryByRole('button', { name: 'Approuver et lancer' })).toBeNull()
    await send('2026, tous')
    await approveButton()
    expect(callsTo(spy, PREPARE)[1].body).toEqual({ message: '2026, tous', thread_id: THREAD })
    // The questions stay readable.
    expect(questions).toBeInTheDocument()
  })

  it('une question simple : « Documents », avec le même texte', async () => {
    await open({ [PREPARE]: prepared(SIMPLE) })
    await send('Quel est le préavis ?')
    expect(await screen.findByText(SIMPLE_REQUEST)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Poser la question à Documents' }))
    expect(screen.getByRole('combobox', { name: 'Assistant' })).toHaveValue('rag')
    expect(screen.getByLabelText('Message')).toHaveValue('Quel est le préavis ?')
  })

  it('impossible : ce que Forge ne sait pas faire, et rien à approuver', async () => {
    await open({ [PREPARE]: prepared(IMPOSSIBLE) })
    await send()
    const list = await screen.findByRole('list', { name: 'Forge ne sait pas encore' })
    expect(list).toHaveTextContent('Chercher sur le web')
    expect(plan()).toBeNull()
  })

  it('aucun plan possible : pourquoi, en mots simples', async () => {
    await open({
      [PREPARE]: failing('mission_not_planned', { problems: ['cycle', 'attaque <b>'] }),
    })
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('mission_not_planned'))
    expect(taskLines(screen.getByRole('list', { name: 'Pourquoi' }))).toEqual([
      MISSION_PROBLEM_MESSAGES.cycle,
    ])
    expect(screen.queryByText(/Raw server message|attaque/)).toBeNull()
  })

  it('aucun plan possible : un clic redemande, ou demande à un autre modèle avec les réponses (spec 058, AC-4)', async () => {
    const other = { ...GEMINI, id: 'other', display_name: 'Autre' }
    const wrong = failing('mission_not_planned', { problems: ['cycle'] })
    const spy = await open({
      'GET /api/agents/mission/models': [json(USABLE), json({ ...USABLE, models: [GEMINI, other] })],
      [PREPARE]: [prepared(ASKING), wrong, wrong, prepared()],
    })
    await send()
    await waitFor(() => expect(screen.getByLabelText('Message')).toBeEnabled())
    await send('De 2026')
    await userEvent.click(await screen.findByRole('button', { name: 'Réessayer' }))
    await waitFor(() => expect(callsTo(spy, PREPARE)).toHaveLength(3))
    expect(callsTo(spy, PREPARE)[2].body).toEqual({ message: 'De 2026', thread_id: THREAD })
    await userEvent.click(await screen.findByRole('button', { name: /^Essayer avec Autre/ }))
    expect(await approveButton()).toBeVisible()
    expect(callsTo(spy, PREPARE)[3].body).toEqual({
      message: `${REQUEST}\n\nDe 2026`,
      model_id: 'other',
      knowledge_base_ids: [KB_CONTRATS.id],
    })
  })

  it('les textes du modèle ne sont jamais du HTML', async () => {
    const hostile: MissionView = {
      ...PENDING,
      tasks: TASKS.map((task) => ({ ...task, name: HOSTILE_NAME, expected: HOSTILE_NAME })),
      expected_items: [{ text: HOSTILE_NAME, form: 'text' }],
      not_possible: [HOSTILE_NAME],
    }
    await open({ [PREPARE]: prepared(hostile) })
    await send()
    await approveButton()
    expect(screen.getAllByText(HOSTILE_NAME).length).toBeGreaterThan(TASKS.length)
    expect(document.querySelector('img, script, b')).toBeNull()
  })

  it('une tâche malformée : aucun plan à approuver', async () => {
    const bad = { ...PENDING, tasks: [{ ...TASKS[0], after: [0] }, ...TASKS.slice(1)] }
    await open({ [PREPARE]: prepared(bad) })
    await send()
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('agent_error'))
    expect(plan()).toBeNull()
  })

  it('une limite de dépense : rien ne part, et le texte revient', async () => {
    await open({ [PREPARE]: refusedByLimit(MY_LIMIT_REACHED) })
    await send()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByLabelText('Message')).toHaveValue(REQUEST)
  })
})

describe('Mission : corriger, refuser, approuver', () => {
  it('une correction remplace le plan', async () => {
    const other = {
      ...PENDING,
      mission_id: 'autre',
      offer: PENDING.offer && { ...PENDING.offer, max_cost_usd: 0.5 },
    }
    await open({ [PREPARE]: [prepared(), prepared(other)] })
    await send()
    await approveButton()
    await send('Sans les pénalités')
    expect(await screen.findByText('0,50 $ au plus')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Approuver et lancer' })).toHaveLength(1)
    expect(screen.getByText(/Ce plan a été remplacé/)).toBeInTheDocument()
  })

  it('une correction qui échoue laisse le plan à approuver', async () => {
    const spy = await open({
      [PREPARE]: [prepared(), failing('mission_not_planned', { problems: ['cycle'] })],
      [APPROVE]: done(),
    })
    await send()
    await approveButton()
    await send('Autrement')
    await screen.findByRole('list', { name: 'Pourquoi' })
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
  })

  it('une correction arrêtée laisse le plan à approuver', async () => {
    const stream = controlledStream()
    const spy = await open({ [PREPARE]: [prepared(), stream.handler], [APPROVE]: done() })
    await send()
    await approveButton()
    await send('Autrement')
    const progress = await screen.findByRole('region', { name: 'Préparation du plan' })
    await userEvent.click(await approveButton())
    expect(callsTo(spy, APPROVE)).toHaveLength(0)
    await userEvent.click(within(progress).getByRole('button', { name: 'Arrêter' }))
    expect(await screen.findByText('La préparation du plan a été arrêtée.')).toHaveFocus()
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
  })

  it('refuser : rien ne suit, et le focus est sur la suite', async () => {
    const spy = await open({ [PREPARE]: prepared(), [REFUSE]: noContent() })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Refuser' }))
    expect(await screen.findByText('Plan refusé.')).toHaveFocus()
    expect(plan()).toBeNull()
    expect(callsTo(spy, APPROVE)).toHaveLength(0)
  })

  it('un prix a changé : le plan à jour, et le nouvel accord porte sur lui (FR-13)', async () => {
    const now = {
      ...PENDING,
      offer: PENDING.offer && { ...PENDING.offer, fingerprint: 'empreinte-2', max_cost_usd: 2.5 },
    }
    const spy = await open({
      [PREPARE]: prepared(),
      [APPROVE]: [apiError(409, 'mission_changed'), done()],
      [GET]: json(now),
    })
    await send()
    await userEvent.click(await approveButton())
    expect(await screen.findByText('2,50 $ au plus')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(messageFor('mission_changed'))
    await userEvent.click(await approveButton())
    await result()
    expect(callsTo(spy, APPROVE).map((c) => c.body)).toEqual([
      { offer: 'empreinte-1' },
      { offer: 'empreinte-2' },
    ])
  })

  it('un plan expiré disparaît ; une autre exécution en cours le laisse', async () => {
    await open({
      [PREPARE]: prepared(),
      [APPROVE]: [apiError(409, 'run_in_progress'), apiError(409, 'plan_not_pending')],
    })
    await send()
    await userEvent.click(await approveButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(messageFor('run_in_progress'))
    await userEvent.click(await approveButton())
    await waitFor(() => expect(plan()).toBeNull())
    expect(screen.getByRole('alert')).toHaveTextContent(messageFor('plan_not_pending'))
  })
})

describe('Mission : suivre et arrêter', () => {
  async function running(routes: Routes = {}) {
    const stream = controlledStream()
    const spy = await open({ [PREPARE]: prepared(), [APPROVE]: stream.handler, ...routes })
    await send()
    await userEvent.click(await approveButton())
    act(() =>
      stream.push(
        METADATA +
          step(0, 'running') +
          step(0, 'done') +
          step(1, 'running', { documents_read: 1, documents_total: 3 }),
      ),
    )
    const progress = await screen.findByRole('region', { name: 'Mission en cours' })
    return { spy, stream, progress }
  }

  it('chaque tâche avec son état, annoncé, puis le résultat', async () => {
    const { stream, progress } = await running()
    await waitFor(() => expect(progress).toHaveFocus())
    const status = within(progress).getByRole('status')
    await waitFor(() => expect(status).toHaveTextContent('1 document lu sur 3'))
    expect(status).toHaveTextContent('Relever les préavis')
    expect(status).toHaveTextContent('1 tâche terminée sur 4')
    const states = () =>
      taskLines(screen.getByRole('list', { name: 'Tâches de la mission' })).map((line) =>
        line?.replace(/^.*(finie|en cours|en attente|échouée|non faite).*$/, '$1'),
      )
    expect(states()).toEqual(['finie', 'en cours', 'en attente', 'en attente'])

    act(() => stream.push(step(1, 'failed') + step(2, 'running')))
    await waitFor(() => expect(status).toHaveTextContent('Relever les pénalités'))
    expect(status).not.toHaveTextContent('document')
    expect(states()).toEqual(['finie', 'échouée', 'en cours', 'en attente'])
    act(() => {
      stream.push(ev('final', FINAL) + ev('done'))
      stream.end()
    })
    const region = await result()
    expect(within(region).getByRole('heading', { name: 'Résultat complet' })).toHaveFocus()
    expect(within(region).getByText('4 finies')).toBeInTheDocument()
    expect(within(region).getByText('2 lus en entier')).toBeInTheDocument()
    expect(within(region).getByRole('button', { name: 'Ouvrir la source 1' })).toBeInTheDocument()
  })

  it('plusieurs tâches ensemble, puis un plan revu (spec 034, AC-9)', async () => {
    const { stream, progress } = await running()
    const status = within(progress).getByRole('status')
    act(() => stream.push(step(2, 'running', { documents_read: 2, documents_total: 2 })))
    await waitFor(() =>
      expect(status).toHaveTextContent('Relever les préavis, Relever les pénalités'),
    )
    expect(status).toHaveTextContent('3 documents lus sur 5')

    const change = { items: [1], causes: ['not_found'], added: ['search', 'write'] }
    act(() =>
      stream.push(
        [1, 2, 3].map((task) => step(task, 'done')).join('') +
          ev('revision', change) +
          step(4, 'running'),
      ),
    )
    const told = 'Plan revu : Le montant des pénalités (non trouvé). Ajouté : Chercher, Rédiger.'
    expect((await screen.findByText(told)).closest('[role=status]')).not.toBeNull()
    expect(status).toHaveTextContent('Tâche ajoutée')
    expect(status).toHaveTextContent('4 tâches terminées sur 6')

    const states = ['done', 'done', 'done', 'done', 'done', 'avoided']
    act(() => {
      stream.push(ev('final', { ...FINAL, states }) + ev('done'))
      stream.end()
    })
    const region = await result()
    expect(within(region).getByText(told)).toBeInTheDocument()
    expect(within(region).getByText('5 finies, 1 pas nécessaire')).toBeInTheDocument()
  })

  // Spec 038 (FR-7, FR-8, AC-4, AC-5).
  it('le modèle de chaque tâche quand ils diffèrent, et une tâche refaite', async () => {
    const strong = { id: 'fort', display_name: 'Claude Opus 5.5', provider: 'anthropic' as const }
    const tasks = TASKS.map((task, place) => ({
      ...task,
      model: place === 0 ? null : place === 3 ? strong : PLAN.model,
    }))
    const offer = PENDING.offer && { ...PENDING.offer, models: [PLAN.model, strong] }
    const mission: MissionView = { ...PENDING, tasks, offer }
    const stream = controlledStream()
    await open({ [PREPARE]: prepared(mission), [APPROVE]: stream.handler })
    await send()
    const button = await approveButton()
    expect(screen.getByText('Modèles', { selector: 'dt' }).parentElement).toHaveTextContent(
      /Gemini 3.8 Flash.*Claude Opus 5.5/,
    )
    const planned = taskLines(screen.getByRole('list', { name: 'Tâches du plan' }))
    expect(planned[0]).not.toContain('Gemini')
    expect(planned[1]).toContain(`Lire · ${PLAN.model.display_name}`)
    expect(planned[3]).toContain('Rédiger · Claude Opus 5.5')

    await userEvent.click(button)
    act(() =>
      stream.push(METADATA + step(0, 'done') + step(1, 'running') + step(1, 'running', { redone: true })),
    )
    const told = 'Refaite une fois avec un modèle plus fort'
    expect(await screen.findByText(told)).toBeInTheDocument()
    act(() => {
      stream.push(ev('final', FINAL) + ev('done'))
      stream.end()
    })
    const lines = within(await result()).getAllByRole('listitem', { hidden: true })
    expect(lines.filter((line) => line.textContent?.includes(told))).toHaveLength(1)
  })

  it('incomplet : les tâches non faites sont dites (FR-18)', async () => {
    await open({
      [PREPARE]: prepared(),
      [APPROVE]: done({
        ...FINAL,
        states: ['done', 'failed', 'done', 'skipped'],
        limits: ['cost'],
        incomplete: true,
        ending: 'incomplete',
        findings: [
          { item: 1, cause: 'not_found' },
          { item: null, cause: 'wrong_number' },
        ],
      }),
    })
    await send()
    await userEvent.click(await approveButton())
    const region = await result()
    expect(within(region).getByRole('heading', { name: 'Résultat incomplet' })).toHaveFocus()
    expect(within(region).getByText('Limite atteinte : coût.')).toBeInTheDocument()
    expect(within(region).getByText('2 finies, 1 échouée, 1 non faite')).toBeInTheDocument()
    // Spec 034, FR-10: what is missing is named, and why.
    const missing = within(region).getByRole('list', { name: 'À compléter ou à vérifier' })
    expect(taskLines(missing)).toEqual([
      'Le montant des pénalités : non trouvé',
      'Le texte : un nombre ne correspond pas à sa source',
    ])
    expect(within(region).getByRole('list', { name: 'Tâches de la mission' })).toBeVisible()
  })

  it('arrêter : la route, puis le flux', async () => {
    const { spy, progress } = await running({ [STOP]: noContent() })
    await userEvent.click(within(progress).getByRole('button', { name: 'Arrêter' }))
    expect(await screen.findByText(messageFor('mission_stopped'))).toHaveFocus()
    expect(callsTo(spy, STOP)).toHaveLength(1)
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(true)
    expect(screen.queryByRole('region', { name: /^Résultat/ })).toBeNull()
  })

  // Spec 059 (FR-1, FR-2): only the route stops it.
  it('un arrêt que le serveur n’a pas reçu est dit, et se demande encore', async () => {
    const { spy, progress } = await running({
      [STOP]: [apiError(503, 'service_unavailable'), noContent()],
    })
    const stop = within(progress).getByRole('button', { name: 'Arrêter' })
    await userEvent.click(stop)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(callsTo(spy, APPROVE)[0].signal?.aborted).toBe(false)
    await userEvent.click(stop)
    expect(await screen.findByText(messageFor('mission_stopped'))).toBeInTheDocument()
  })

  it('une connexion perdue est reprise, sans rien approuver de nouveau', async () => {
    const { spy, stream } = await running({
      [FOLLOW]: sse(METADATA + step(0, 'done') + ev('final', FINAL) + ev('done')),
    })
    act(() => stream.cut())
    expect(await screen.findByRole('region', { name: /^Résultat/ }, { timeout: 3000 })).toBeVisible()
    expect(callsTo(spy, APPROVE)).toHaveLength(1)
  })
})

describe('Mission : un assistant demandé (spec 060)', () => {
  const WANTED: MissionView = { ...IMPOSSIBLE, not_possible: [], assistant: true }
  const ask = async (canMake: boolean) => {
    const spy = mockFetch({
      ...ROUTES,
      [PREPARE]: prepared(WANTED),
      'GET /api/forge': json({ knowledge_bases: [] }),
      'GET /api/agent-guide': json({ guide: null }),
      'POST /api/agent-guide': apiError(503, 'service_unavailable'),
    })
    render(
      <DraftMemoryContext value={createDraftMemory()}>
        <ForgeNavigationProvider value={{ offers: () => canMake, open: vi.fn() }}>
          <ChatPanel orgId={ORG} permissions={MEMBER_PERMISSIONS} />
        </ForgeNavigationProvider>
      </DraftMemoryContext>,
    )
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'Mission')
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
    await screen.findByText(GEMINI.display_name)
    await send('Je veux créer un assistant')
    return spy
  }

  it('le bouton ouvre la création, avec la demande (AC-2)', async () => {
    const spy = await ask(true)
    await userEvent.click(await screen.findByRole('button', { name: "Créer l'assistant" }))
    await waitFor(() =>
      expect(callsTo(spy, 'POST /api/agent-guide').map((call) => call.body)).toEqual([
        { request: 'Je veux créer un assistant', mission_id: WANTED.mission_id },
      ]),
    )
    expect(screen.getByRole('combobox', { name: 'Assistant' })).toHaveDisplayValue('Forge')
  })

  it('sans la permission : dit, sans bouton (AC-3)', async () => {
    await ask(false)
    expect(await screen.findByText(CANNOT_MAKE_ASSISTANT)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: "Créer l'assistant" })).toBeNull()
  })
})

describe('Mission : dans l’historique (FR-25)', () => {
  const past = (mission: MissionView, changes = {}): ConversationView['exchanges'][number] => ({
    position: 0,
    question: REQUEST,
    answer: { status: 'none' },
    page_site: null,
    mission: { ...mission, offer: null },
    ...changes,
  })
  const reopen = (exchanges: ConversationView['exchanges'], routes: Routes = {}, automatic = false) => {
    const view: ConversationView = {
      id: THREAD,
      title: 'Contrats',
      agent: { kind: 'mission', name: null },
      last_message_at: '2026-12-29T10:00:00Z',
      model: PLAN.model,
      automatic,
      configured_agent_id: null,
      knowledge_bases: null,
      continuation: { possible: true, reason: null },
      exchanges,
      has_older: false,
    }
    const spy = mockFetch({
      ...ROUTES,
      [`GET /api/conversations/${THREAD}`]: json(view),
      ...routes,
    })
    render(
      <HistoryConversation orgId={ORG} conversationId={THREAD} canDownload onNew={vi.fn()} />,
    )
    return spy
  }

  it('un plan en attente est repris, avec son offre du moment', async () => {
    const spy = reopen([past(PENDING)], { [GET]: json(PENDING), [APPROVE]: done() })
    await userEvent.click(await approveButton())
    await result()
    expect(screen.getAllByRole('heading', { level: 2, name: REQUEST })).toHaveLength(1)
    expect(callsTo(spy, APPROVE)[0].body).toEqual({ offer: 'empreinte-1' })
  })

  // Spec 059 (AC-9).
  it('une Mission au travail est suivie depuis son début, et rien ne la relance', async () => {
    const atWork: MissionView = {
      ...PENDING,
      status: 'running',
      offer: null,
      // The events tell it again.
      tasks: TASKS.map((task) => ({ ...task, state: 'done' })),
    }
    const stream = controlledStream()
    const spy = reopen([past(atWork)], { [GET]: json(atWork), [FOLLOW]: stream.handler })
    await waitFor(() => expect(callsTo(spy, FOLLOW)).toHaveLength(1))
    act(() => stream.push(METADATA + step(0, 'done') + step(1, 'running')))
    const progress = await screen.findByRole('region', { name: 'Mission en cours' })
    await waitFor(() => expect(progress).toHaveTextContent('1 tâche terminée sur 4'))
    expect(screen.queryByText(/Quitter cet écran/)).toBeNull()
    act(() => {
      stream.push(ev('final', FINAL) + ev('done'))
      stream.end()
    })
    await result()
    expect(screen.getAllByRole('heading', { level: 2, name: REQUEST })).toHaveLength(1)
    expect(callsTo(spy, APPROVE)).toHaveLength(0)
  })

  it('finie avant d’être suivie : la conversation est relue', async () => {
    const atWork: MissionView = { ...PENDING, status: 'running', offer: null }
    const over: MissionView = { ...atWork, status: 'interrupted' }
    const conversation = `GET /api/conversations/${THREAD}`
    const spy = reopen([past(atWork)], {
      [GET]: [json(atWork), json(over)],
      [FOLLOW]: apiError(409, 'mission_not_running'),
    })
    await waitFor(() => expect(callsTo(spy, conversation)).toHaveLength(2))
  })

  it('un serveur reparti sans elle : c’est dit, une fois', async () => {
    const atWork: MissionView = { ...PENDING, status: 'running', offer: null }
    const spy = reopen([past(atWork)], {
      [GET]: json(atWork),
      [FOLLOW]: apiError(409, 'mission_not_running'),
    })
    expect(await screen.findByText(messageFor('mission_not_running'))).toBeInTheDocument()
    expect(callsTo(spy, FOLLOW)).toHaveLength(1)
  })

  // Spec 038: the plan is the work of the strong model, whatever that of the conversation.
  it('le modèle choisi par Forge : le coût de préparation est celui du modèle fort', async () => {
    reopen([past(PENDING)], { [GET]: json(PENDING) }, true)
    expect(await screen.findByText('Préparation du plan : 0,40 $ au plus')).toBeInTheDocument()
  })

  it('un plan qui ne peut plus être approuvé se refuse encore', async () => {
    reopen([past(PENDING)], { [GET]: json({ ...PENDING, offer: null }), [REFUSE]: noContent() })
    expect(await screen.findByText(/ne peut plus être approuvé/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver et lancer' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Refuser' }))
    expect(await screen.findByText('Plan refusé.')).toBeInTheDocument()
  })

  it('une Mission finie : ses tâches et son résultat ; les autres disent leur fin', async () => {
    const finished: MissionView = {
      ...PENDING,
      status: 'completed',
      tasks: TASKS.map((task, place) => ({ ...task, state: 'done', redone: place === 1 })),
      revisions: [{ items: [1], causes: ['no_source'], added: ['write'] }],
      added: ['done'],
      ending: 'incomplete',
      findings: [{ item: 1, cause: 'doubt' }],
    }
    const spy = reopen([
      past({ ...SIMPLE, mission_id: 'm0' }, { question: 'Une question' }),
      past({ ...PENDING, mission_id: 'm1', status: 'refused' }, { position: 1, question: 'Non' }),
      past(finished, {
        position: 2,
        question: 'Oui',
        answer: {
          status: 'shown',
          text: 'Trois mois [1].',
          outcome: 'answered',
          citations: [{ ...SOURCE, document_name: NORD.name }],
          message_id: MESSAGE,
          blocks: [],
          limits: [],
          page_sources: [], calculations: [], web: null,
        },
      }),
    ])
    expect(await screen.findByText('Plan refusé.')).toBeInTheDocument()
    expect(screen.getByText(SIMPLE_REQUEST)).toBeInTheDocument()
    expect(screen.getByText('5 finies')).toBeInTheDocument()
    expect(screen.getAllByText('Refaite une fois avec un modèle plus fort')).toHaveLength(1)
    expect(screen.getByText('Résultat incomplet')).toBeInTheDocument()
    expect(screen.getByText('Le montant des pénalités : à vérifier')).toBeInTheDocument()
    expect(screen.getByText(/^Plan revu : .*sans source.* Ajouté : Rédiger\.$/)).toBeInTheDocument()
    expect(screen.getByText(/Trois mois/)).toBeInTheDocument()
    expect(screen.queryByText('Aucun résultat')).toBeNull()
    expect(callsTo(spy, `GET /api/missions/${MISSION}`)).toHaveLength(0)
  })
})

describe('garder une mission comme méthode (spec 039, FR-1, FR-12)', () => {
  const name = 'Enregistrer comme méthode'
  const finished = async (view: MissionView, final = FINAL) => {
    const save = vi.fn()
    mockFetch({ ...ROUTES, [PREPARE]: prepared(view), [APPROVE]: done(final) })
    render(
      <SaveAsMethodProvider value={save}>
        <ChatPanel orgId={ORG} permissions={MEMBER_PERMISSIONS} />
      </SaveAsMethodProvider>,
    )
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: 'Assistant' }), 'Mission')
    await userEvent.click(await screen.findByRole('checkbox', { name: /^Contrats/ }))
    await screen.findByText(GEMINI.display_name)
    await send()
    await userEvent.click(await approveButton())
    await result()
    return save
  }

  it('sous un résultat complet', async () => {
    const save = await finished(PENDING)
    await userEvent.click(screen.getByRole('button', { name }))
    expect(save).toHaveBeenCalledWith(MISSION)
  })

  it.each([
    ['incomplet', PENDING, { ...FINAL, ending: 'incomplete', incomplete: true } as const],
    ["d'une méthode reçue", { ...PENDING, from_method: 'received' } as const, FINAL],
  ])('jamais sous un résultat %s', async (_, view, final) => {
    await finished(view, final)
    expect(screen.queryByRole('button', { name })).toBeNull()
  })
})

describe('refaire une mission à des dates régulières (spec 063, AC-9)', () => {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const WEEKLY: MissionView = { ...PENDING, regular: MONDAY, can_be_regular: true }
  const again = { name: 'Refaire régulièrement' }
  const OFFER = 'GET /api/regular-tasks/offer'
  const CREATE = 'POST /api/regular-tasks'
  const offer = {
    terms: 'a'.repeat(64),
    rhythm: MONDAY,
    knowledge_bases: [KB_CONTRATS.name],
    models: [PLAN.model],
    max_cost_usd: 1.25,
  }

  it("l'horaire se relit sur le plan, et part avec l'accord", async () => {
    const spy = await open({ [PREPARE]: prepared(WEEKLY), [APPROVE]: done(), [LIST]: json([REGULAR]) })
    await send()
    await userEvent.selectOptions(await screen.findByLabelText('Jour'), 'vendredi')
    expect(screen.getByText(/1,25 \$ au plus chaque fois/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Lancer et répéter' }))
    await result()
    expect(callsTo(spy, APPROVE)[0].body).toEqual({
      offer: 'empreinte-1',
      regular: { ...MONDAY, weekday: 4, timezone: zone },
    })
    expect(screen.queryByRole('button', again)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Voir la tâche régulière' }))
    expect(await screen.findByRole('button', { name: /^Arrêter/ })).toBeInTheDocument()
  })

  it('« Lancer une seule fois » ne répète rien', async () => {
    const spy = await open({ [PREPARE]: prepared(WEEKLY), [APPROVE]: done() })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: 'Lancer une seule fois' }))
    await result()
    expect(callsTo(spy, APPROVE)[0].body).toEqual({ offer: 'empreinte-1' })
  })

  it('un plan qui fait sortir quelque chose ne se répète pas, et c’est dit', async () => {
    await open({ [PREPARE]: prepared({ ...WEEKLY, can_be_regular: false }), [APPROVE]: done() })
    await send()
    expect(await screen.findByText(/ne peut pas se refaire tout seul/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Rythme')).toBeNull()
    await userEvent.click(await approveButton())
    await result()
    expect(screen.queryByRole('button', again)).toBeNull()
  })

  it('sous un résultat : le coût et les bases d’abord, puis l’accord sur eux', async () => {
    const spy = await open({
      [PREPARE]: prepared({ ...PENDING, can_be_regular: true }),
      [APPROVE]: done(),
      [OFFER]: json(offer),
      [CREATE]: [apiError(409, 'mission_changed'), json([REGULAR], 201)],
      [LIST]: json([REGULAR]),
    })
    await send()
    await userEvent.click(await approveButton())
    await result()
    await userEvent.click(screen.getByRole('button', again))
    const form = await screen.findByRole('form', again)
    expect(form).toHaveTextContent(/1,25 \$ au plus chaque fois/)
    expect(form).toHaveTextContent(KB_CONTRATS.name)
    await userEvent.click(within(form).getByRole('button', { name: 'Répéter' }))
    expect(await screen.findByText(messageFor('mission_changed'))).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', again))
    await userEvent.click(await screen.findByRole('button', { name: 'Répéter' }))
    expect(await screen.findByRole('button', { name: /^Arrêter/ })).toBeInTheDocument()
    expect(callsTo(spy, CREATE)[1].body).toEqual({
      mission_id: MISSION,
      terms: offer.terms,
      schedule: { ...MONDAY, timezone: zone },
    })
  })
})
