/** What Forge answers to the panel of the copilot (spec 042). */
import type { CopilotFinal, CopilotSetup } from '../extension/copilotApi'
import type { UsableModels } from '../lib/api'
import { type Handler, json, sse } from './fetch'
import { OPUS_MODEL, QWEN_MODEL } from './fixtures'

export const ACME = { id: 'org-acme', name: 'Acme' }
export const RULES = { id: 'kb-rules', name: 'Règlement', confidential: false }

export const setupOf = (changes: Partial<CopilotSetup> = {}): CopilotSetup => ({
  access: 'confidential',
  forbidden_sites: ['mabanque.fr'],
  knowledge_bases: [RULES],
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
