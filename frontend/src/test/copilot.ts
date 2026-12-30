/** What Forge answers to the panel of the copilot (spec 042). */
import type {
  CopilotActionsProposal,
  CopilotFinal,
  CopilotSetup,
  ProposedAction,
} from '../extension/copilotApi'
import type { ElementKind, ElementSigns, SeenElement } from '../extension/hands'
import type { UsableModels } from '../lib/api'
import { type Handler, json, noContent, sse } from './fetch'
import { OPUS_MODEL, QWEN_MODEL } from './fixtures'

export const ACME = { id: 'org-acme', name: 'Acme' }
export const RULES = { id: 'kb-rules', name: 'Règlement', confidential: false }

export const setupOf = (changes: Partial<CopilotSetup> = {}): CopilotSetup => ({
  access: 'confidential',
  forbidden_sites: ['mabanque.fr'],
  knowledge_bases: [RULES],
  may_act: false,
  needs_new_link: false,
  action_sites: [],
  ...changes,
})

export const usable = (changes: Partial<UsableModels> = {}): UsableModels => ({
  models: [OPUS_MODEL, QWEN_MODEL],
  default_model_id: OPUS_MODEL.id,
  confidential_scope: false,
  not_permitted_for_confidential: [],
  ...changes,
})

export const finalOf = (changes: Partial<CopilotFinal> = {}): CopilotFinal => ({
  text: 'Le plafond est de 800 euros [1].',
  outcome: 'answered',
  citations: [],
  message_id: 'message-1',
  searched_question: null,
  truncated: false,
  blocks: [],
  page_excerpts: [{ n: 1, text: 'Le plafond des achats sans devis est de 800 euros.' }],
  ...changes,
})

const event = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`

export const answerOf = (final: CopilotFinal = finalOf()): string =>
  event('metadata', {
    thread_id: 'thread-1',
    model: {
      id: OPUS_MODEL.id,
      display_name: OPUS_MODEL.display_name,
      provider: OPUS_MODEL.provider,
    },
  }) +
  event('token', { text: 'Brouillon ' }) +
  event('final', final) +
  event('done', {})

export function copilotRoutes(routes: Record<string, Handler | Handler[]> = {}) {
  return {
    'GET /api/copilot/organizations': json([ACME]),
    'GET /api/copilot/setup': json(setupOf()),
    'POST /api/copilot/models': json(usable()),
    'POST /api/copilot/choice': json({ forge: null }),
    'POST /api/copilot/ask': sse(answerOf()),
    ...routes,
  }
}

// --- acting on a page (spec 043) ---

const SIGNS: ElementSigns = {
  type: '',
  autocomplete: '',
  names: '',
  shape: null,
  sends: false,
  leads: false,
  away: false,
  downloads: false,
  reacts: false,
}
export const CRM = 'https://crm.example.com/fiche?id=TEMOIN-ADRESSE'
export const seenAs = (
  n: number,
  kind: ElementKind,
  label: string,
  changes: Partial<Omit<SeenElement, 'signs'>> = {},
  signs: Partial<ElementSigns> = {},
): SeenElement => ({
  n,
  kind,
  label,
  options: [],
  filled: false,
  value: '',
  ...changes,
  signs: { ...SIGNS, ...signs },
})
/** The page of a customer: what is typed in it already stays in the panel. */
export const FORM_ELEMENTS: SeenElement[] = [
  seenAs(1, 'text', 'Nom', { filled: true, value: 'TEMOIN-ANCIEN' }),
  seenAs(2, 'choice', 'Civilité', { options: ['—', 'Madame', 'Monsieur'], value: '—' }),
  seenAs(3, 'button', 'Envoyer', {}, { sends: true, type: 'submit' }),
  seenAs(4, 'button', 'Payer', {}, { type: 'button' }),
  seenAs(5, 'button', 'Détails', {}, { shape: 'fold' }),
]
export const actionOf = (
  element: number,
  kind: ProposedAction['kind'],
  value = '',
  changes: Partial<ProposedAction> = {},
): ProposedAction => ({
  element,
  kind,
  value,
  origin: kind === 'click' || kind === 'scroll' ? null : 'person',
  source: null,
  flagged: false,
  ...changes,
})
export const proposalOf = (
  actions: ProposedAction[],
  by_hand: number[] = [],
): CopilotActionsProposal => ({
  actions,
  by_hand,
  model: { id: OPUS_MODEL.id, display_name: OPUS_MODEL.display_name, provider: OPUS_MODEL.provider },
})
export const FILLED = proposalOf([
  actionOf(1, 'fill', 'Pangolin'),
  actionOf(2, 'choose', 'Madame', {
    origin: 'document',
    source: { document_name: 'Fiche.pdf', text: 'Madame Pangolin' },
  }),
  actionOf(3, 'click'),
])
export const ACTING = setupOf({ may_act: true, action_sites: ['crm.example.com'] })
export const actionRoutes = (
  proposal: CopilotActionsProposal = FILLED,
  routes: Record<string, Handler | Handler[]> = {},
) =>
  copilotRoutes({
    'GET /api/copilot/setup': json(ACTING),
    'POST /api/copilot/actions': json(proposal),
    'POST /api/copilot/actions/done': noContent(),
    ...routes,
  })
