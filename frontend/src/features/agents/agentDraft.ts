/** What the form of an agent holds, and what it sends (spec 009, plan « Frontend »; spec 015). */
import type {
  ConfiguredAgentContent,
  ConfiguredAgentDetail,
  ConfiguredAgentDraftSave,
  ConfiguredAgentState,
} from '../../lib/api'

/** The bounds of `app/schemas/configured_agents.py`; the server checks them again. */
export const NAME_MAX = 80
export const DESCRIPTION_MAX = 300
export const INSTRUCTIONS_MAX = 4000
export const QUESTIONS_MAX = 4
export const QUESTION_MAX = 150

export interface AgentDraft {
  name: string
  description: string
  instructions: string
  knowledgeBaseIds: string[]
  /** Null: the organization's default. */
  defaultModelId: string | null
  /** As typed: an empty one is a field not filled yet. */
  suggestedQuestions: string[]
}

export const EMPTY_DRAFT: AgentDraft = {
  name: '',
  description: '',
  instructions: '',
  knowledgeBaseIds: [],
  defaultModelId: null,
  suggestedQuestions: [],
}

/** What its owner works on: the draft if there is one, else what is published. */
export function contentOf(agent: ConfiguredAgentDetail): ConfiguredAgentContent {
  return agent.draft ?? agent
}

export function draftOf(agent: ConfiguredAgentDetail): AgentDraft {
  const content = contentOf(agent)
  return {
    name: content.name,
    description: content.description,
    instructions: content.instructions,
    knowledgeBaseIds: content.knowledge_bases.map((base) => base.id),
    defaultModelId: content.default_model_id,
    suggestedQuestions: content.suggested_questions,
  }
}

export function stateOf({ version, draft }: ConfiguredAgentDetail): ConfiguredAgentState {
  return { version, revision: draft?.revision ?? null }
}

/** Trimmed as the server does; a question left empty is none, and holds on one line. */
export function sentBy(draft: AgentDraft): Omit<ConfiguredAgentDraftSave, keyof ConfiguredAgentState> {
  return {
    name: draft.name.trim(),
    description: draft.description.trim(),
    instructions: draft.instructions.trim(),
    default_model_id: draft.defaultModelId,
    knowledge_base_ids: draft.knowledgeBaseIds,
    suggested_questions: draft.suggestedQuestions
      .map((question) => question.replace(/[\p{Cc}\p{Zl}\p{Zp}]/gu, ' ').trim())
      .filter((question) => question !== ''),
  }
}

/** Whether saving `draft` would change something; the order of the bases does not count. */
export function differs(saved: AgentDraft, draft: AgentDraft): boolean {
  const comparable = (one: AgentDraft) => {
    const sent = sentBy(one)
    return JSON.stringify({ ...sent, knowledge_base_ids: sent.knowledge_base_ids.toSorted() })
  }
  return comparable(saved) !== comparable(draft)
}
