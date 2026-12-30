import type { MethodDetail, MethodDraft, MethodLaunch, WorkflowSummary } from '../lib/api'
import { KB_CONTRATS, PRICED_GEMINI, WORKFLOW } from './fixtures'
import { MISSION } from './mission'

/** « Relances » (spec 039), Carole's: what its Mission gives, then the method. */
export const METHOD = '77777777-7777-4777-8777-777777777777'
export const DRAFT_OF = 'GET /api/methods/draft'
export const PROPOSE = 'POST /api/methods/variables'
export const CREATE = 'POST /api/methods'
export const ONE = `GET /api/methods/${METHOD}`
export const CHANGE = `PUT /api/methods/${METHOD}`
export const STANDS = `GET /api/methods/${METHOD}/launch`
export const LAUNCH = `POST /api/methods/${METHOD}/launch`
export { MISSION }

const { id, display_name, provider } = PRICED_GEMINI

export const DRAFT: MethodDraft = {
  goal: 'Relancer les impayés de mars',
  deliverable: 'Une lettre par retard',
  constraints: ['En français'],
  tasks: [
    {
      name: 'Trouver les retards',
      capability: 'search',
      instructions: 'loyer mars',
      expected: 'Les retards',
      after: [],
      knowledge_bases: [{ id: KB_CONTRATS.id, name: KB_CONTRATS.name }],
      max_documents: 8,
      recent_days: null,
      words: null,
      period: null,
      tool: null,
    },
    {
      name: 'Écrire les lettres',
      capability: 'write',
      instructions: 'Écrire à […], sans parler de marsouin',
      expected: 'Les lettres',
      after: [0],
      knowledge_bases: [],
      max_documents: null,
      recent_days: null,
      words: null,
      period: null,
      tool: null,
    },
  ],
  expected_items: [{ text: 'Les lettres de mars', form: 'list' }],
  variables: [],
  removed: 1,
  help: { model: { id, display_name, provider }, max_cost_usd: 0.01 },
}

export const RELANCES: MethodDetail = {
  id: METHOD,
  name: 'Relances',
  description: '',
  goal: 'Relancer les impayés de {{mois}}',
  deliverable: DRAFT.deliverable,
  constraints: [],
  tasks: DRAFT.tasks.map((task, i) => (i === 0 ? { ...task, instructions: 'loyer {{mois}}' } : task)),
  expected_items: DRAFT.expected_items,
  variables: [{ name: 'mois', question: 'Quel mois ?', kind: 'text' }],
  confidential: false,
  shared_with_organization: false,
  shares: [],
}

export const STANDING: MethodLaunch = {
  id: METHOD,
  name: 'Relances',
  description: '',
  steps: DRAFT.tasks.map(({ name, capability }) => ({ name, capability })),
  questions: [{ text: 'Quel mois ?', kind: 'text' }],
  knowledge_bases: [{ id: KB_CONTRATS.id, name: KB_CONTRATS.name }],
  total_knowledge_bases: 1,
  missing_capabilities: [],
  models: {
    models: [PRICED_GEMINI],
    default_model_id: id,
    confidential_scope: false,
    not_permitted_for_confidential: [],
  },
}

/** As the list of the agents tells it to its owner. */
export const LISTED: WorkflowSummary = {
  ...WORKFLOW,
  id: METHOD,
  name: 'Relances',
  description: '',
  steps: [],
  questions: [{ text: 'Quel mois ?', kind: 'short', required: true }],
  readable_knowledge_bases: 1,
  total_knowledge_bases: 1,
  method: {
    steps: STANDING.steps,
    use: { launches: 4, complete: 3, average_cost_usd: 0.12 },
  },
}
