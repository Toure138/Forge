/** Test data of the proposals (spec 021): Carole describes a need, with a Gemini model. */
import type { ProposalOptions, WorkflowProposal } from '../lib/api'
import { ev } from './analysis'
import { OPUS_MODEL, PRICED_GEMINI, WORKFLOW_DETAIL } from './fixtures'

export const OPTIONS = 'GET /api/workflow-proposals/options'
export const PROPOSALS = 'POST /api/workflow-proposals'

const refOf = ({ id, display_name, provider }: typeof PRICED_GEMINI) => ({
  id,
  display_name,
  provider,
})
export const GEMINI = refOf(PRICED_GEMINI)
export const OPUS = refOf(OPUS_MODEL)

export const PROPOSAL_OPTIONS: ProposalOptions = {
  models: [
    { model: GEMINI, max_cost_usd: 0.334321 },
    { model: OPUS, max_cost_usd: 0.91 },
  ],
  default_model_id: GEMINI.id,
}

/** « Faire valider », third, was added by Forge. */
export const PROPOSAL: WorkflowProposal = {
  outcome: 'proposal',
  name: 'Préavis des contrats de nettoyage',
  description: 'Compare le préavis, contrat par contrat.',
  steps: WORKFLOW_DETAIL.steps,
  why: [
    'Pour savoir quels contrats comparer.',
    'Pour trouver ces contrats.',
    null,
    'Pour relever chaque préavis.',
    'Pour tout voir dans un tableau.',
  ],
  suited_base: 'des contrats',
  to_check: ["J'ai retenu 12 contrats au plus."],
  not_done: ['Envoyer le tableau par courriel.'],
}

export const METADATA = ev('metadata', { model: GEMINI })
/** A whole stream that ends with this outcome. */
export const outcome = (final: object) => METADATA + ev('final', final) + ev('done', {})
