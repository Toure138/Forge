/** What the form of an agent holds, and what it sends (spec 009, plan « Frontend »). */
import type { ConfiguredAgentDetail, ConfiguredAgentUpdate } from '../../lib/api'

/** The bounds of `app/schemas/configured_agents.py`; the server checks them again. */
export const NAME_MAX = 80
export const DESCRIPTION_MAX = 300
export const INSTRUCTIONS_MAX = 4000

export interface AgentDraft {
  name: string
  description: string
  instructions: string
  knowledgeBaseIds: string[]
  /** Null: the organization's default. */
  defaultModelId: string | null
}

export const EMPTY_DRAFT: AgentDraft = {
  name: '',
  description: '',
  instructions: '',
  knowledgeBaseIds: [],
  defaultModelId: null,
}

export function draftOf(agent: ConfiguredAgentDetail): AgentDraft {
  return {
    name: agent.name,
    description: agent.description,
    instructions: agent.instructions,
    knowledgeBaseIds: agent.knowledge_bases.map((base) => base.id),
    defaultModelId: agent.default_model_id,
  }
}

/**
 * The fields of `draft` that differ from `saved`, trimmed as the server does: those only are sent,
 * so an unusable default model or a base I can no longer read never blocks another change.
 */
export function changesOf(saved: AgentDraft, draft: AgentDraft): ConfiguredAgentUpdate {
  const changes: ConfiguredAgentUpdate = {}
  for (const field of ['name', 'description', 'instructions'] as const) {
    const text = draft[field].trim()
    if (text !== saved[field].trim()) changes[field] = text
  }
  if (draft.defaultModelId !== saved.defaultModelId) {
    changes.default_model_id = draft.defaultModelId
  }
  const same =
    draft.knowledgeBaseIds.length === saved.knowledgeBaseIds.length &&
    draft.knowledgeBaseIds.every((id) => saved.knowledgeBaseIds.includes(id))
  if (!same) changes.knowledge_base_ids = draft.knowledgeBaseIds
  return changes
}
