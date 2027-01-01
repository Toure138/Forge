import type { MissionFinal, MissionTask, MissionView } from '../lib/api'
import { MESSAGE, NORD, PLAN, SOURCE, SUD, THREAD, ev } from './analysis'
import { type Handler, sse } from './fetch'
import { KB_CONTRATS } from './fixtures'

/** The Missions of the tests (spec 033): a plan of four tasks on « Contrats », and its result. */
export const MISSION = '88888888-8888-4888-8888-888888888888'
export const PREPARE = 'POST /api/agents/mission/stream'
export const COSTS = 'GET /api/missions/preparation-costs'
export const GET = `GET /api/missions/${MISSION}`
export const APPROVE = `POST /api/missions/${MISSION}/approve`
export const FOLLOW = `GET /api/missions/${MISSION}/follow`
export const REFUSE = `POST /api/missions/${MISSION}/refuse`
export const STOP = `POST /api/missions/${MISSION}/stop`

const task = (name: string, changes: Partial<MissionTask>): MissionTask => ({
  name,
  capability: 'read',
  instructions: `Consigne de « ${name} »`,
  expected: `Ce que rend « ${name} »`,
  after: [],
  knowledge_bases: [],
  max_documents: null,
  recent_days: null,
  addresses: [],
  words: null,
  period: null,
  tool: null,
  state: 'waiting',
  model: null,
  redone: false,
  ...changes,
})

export const TASKS: MissionTask[] = [
  task('Trouver les contrats', {
    capability: 'search',
    knowledge_bases: [KB_CONTRATS.name],
    max_documents: 8,
    recent_days: 90,
  }),
  task('Relever les préavis', { after: [0] }),
  task('Relever les pénalités', { after: [0] }),
  task('Écrire la comparaison', { capability: 'write', after: [1, 2] }),
]

export const PENDING: MissionView = {
  mission_id: MISSION,
  status: 'pending',
  understanding: {
    goal: 'Comparer les contrats',
    deliverable: 'Un tableau',
    constraints: ['En français'],
    assumptions: ['Les contrats en cours seulement'],
    missing: [],
  },
  questions: [],
  tasks: TASKS,
  not_possible: ["Envoyer le tableau par courriel n'existe pas encore"],
  slides: false,
  deposit: null,
  emails: false,
  closed: [],
  assistant: false,
  expected_items: [
    { text: 'Les préavis comparés', form: 'table' },
    { text: 'Le montant des pénalités', form: 'text' },
  ],
  revisions: [],
  added: [],
  ending: null,
  findings: [],
  offer: {
    fingerprint: 'empreinte-1',
    knowledge_bases: [{ id: KB_CONTRATS.id, name: KB_CONTRATS.name }],
    model: PLAN.model,
    models: [PLAN.model],
    max_documents: 8,
    max_minutes: 30,
    max_cost_usd: 1.25,
  },
  expires_at: '2026-12-30T12:00:00Z',
  from_method: null,
  regular: null,
  can_be_regular: false,
  is_regular: false,
}
const without = { tasks: [], not_possible: [], expected_items: [], offer: null }
export const ASKING: MissionView = {
  ...PENDING,
  ...without,
  status: 'asking',
  questions: ['Quelle période ?', 'Quels contrats ?'],
}
export const SIMPLE: MissionView = { ...PENDING, ...without, status: 'simple' }
export const IMPOSSIBLE: MissionView = {
  ...PENDING,
  ...without,
  status: 'impossible',
  not_possible: ['Chercher sur le web'],
}

export const FINAL: MissionFinal = {
  text: '# Comparaison\n\nNord : trois mois [1].',
  outcome: 'answered',
  citations: [SOURCE],
  message_id: MESSAGE,
  states: ['done', 'done', 'done', 'done'],
  ending: 'complete',
  findings: [],
  readings: [
    { document_id: NORD.document_id, name: NORD.name, reading: 'full' },
    { document_id: SUD.document_id, name: SUD.name, reading: 'full' },
  ],
  limits: [],
  incomplete: false,
  truncated: false,
  blocks: [],
  calculations: [],
  web: null,
  outside: null,
  no_emails: null,
}

export const METADATA = ev('metadata', { thread_id: THREAD, model: PLAN.model })
/** As the server writes it: what is null is left out. */
export const step = (task: number, state: string, read: object = {}) =>
  ev('step', { task, state, ...read })
export const prepared = (mission: MissionView = PENDING): Handler =>
  sse(METADATA + ev('step', { state: 'running' }) + ev('mission', mission) + ev('done'))
export const failing = (code: string, details: object = {}): Handler =>
  sse(METADATA + ev('error', { code, message: 'Raw server message.', ...details }) + ev('done'))
export const done = (final: MissionFinal = FINAL): Handler =>
  sse(
    METADATA +
      TASKS.map((_, place) => step(place, 'running') + step(place, 'done')).join('') +
      ev('final', final) +
      ev('done'),
  )
