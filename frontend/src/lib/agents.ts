/**
 * Agents as named in the UI (spec 009). The name of a configured agent and of its owner are written
 * by users (untrusted): render them as React text only.
 */
import type {
  ConfiguredAgentDetail,
  ConfiguredAgentField,
  ConfiguredAgentSummary,
  HistoryEntry,
} from './api'

/** Display only: what the server gets is always the name of the agent (`rag`, `analyst`, `mission`). */
const BUILTIN_LABELS: Readonly<Record<string, string>> = {
  analyst: 'Analyste',
  assistant: 'Assistant',
  forge: 'Forge',
  mission: 'Mission',
  rag: 'Documents',
}

/** The French name of an agent of Forge; an unknown one is shown as it is. */
export function builtinAgentLabel(name: string): string {
  return Object.hasOwn(BUILTIN_LABELS, name) ? BUILTIN_LABELS[name] : name
}

/** What a version of an agent holds (spec 015). */
export const AGENT_FIELD_LABELS: Readonly<Record<ConfiguredAgentField, string>> = {
  name: 'nom',
  description: 'description',
  instructions: 'instructions',
  default_model_id: 'modèle par défaut',
  knowledge_base_ids: 'bases',
  suggested_questions: 'questions suggérées',
}

/** « 1 base n'a pas été reprise. », never which one; null when all were taken back. */
export function leftOutMessage(count: number): string | null {
  if (count === 0) return null
  return count === 1 ? "1 base n'a pas été reprise." : `${count} bases n'ont pas été reprises.`
}

/** Who may use an agent, or launch a workflow, besides its owner. */
export type Sharing = Pick<ConfiguredAgentDetail, 'shared_with_organization' | 'shares'>

/** « Partagé avec 2 personnes »: for its owner only. */
export function sharingLabel({ shared_with_organization, shares }: Sharing): string {
  const people = `${shares.length} personne${shares.length > 1 ? 's' : ''}`
  if (shared_with_organization) {
    return shares.length === 0
      ? "Partagé avec toute l'organisation"
      : `Partagé avec toute l'organisation et ${people}`
  }
  return shares.length === 0 ? 'Privé' : `Partagé avec ${people}`
}

/** Whose an agent or a workflow is, for the person who reads. */
export type Owned = Pick<ConfiguredAgentSummary, 'is_owner' | 'owner_name'>

/** « Juridique · Alice »: in a list, two agents may have the same name (FR-2). */
export function configuredAgentLabel({ name, ...owned }: Owned & { name: string }): string {
  const owner = owned.is_owner ? 'votre assistant' : owned.owner_name
  return owner === null ? name : `${name} · ${owner}`
}

const VOWEL = /^[aeiouàâäéèêëîïôöùûü]/i

/** « Assistant de Carole », « Assistant d'Alice »; null when the agent has no owner left (FR-19). */
export function agentOwnerLine({ is_owner, owner_name }: Owned): string | null {
  if (is_owner) return 'Votre assistant'
  if (owner_name === null) return null
  return VOWEL.test(owner_name) ? `Assistant d'${owner_name}` : `Assistant de ${owner_name}`
}

/** « Vos accès »: how many of the bases I can read, never which ones (FR-11). */
export function accessLabel({
  readable_knowledge_bases: readable,
  total_knowledge_bases: total,
}: Pick<ConfiguredAgentSummary, 'readable_knowledge_bases' | 'total_knowledge_bases'>): string {
  if (readable === 0) return 'Aucune base accessible'
  const bases = `${readable} base${readable > 1 ? 's' : ''}`
  return readable === total ? bases : `${bases} sur ${total}`
}

/** An agent without any base works on the files given to it (spec 049, FR-9). */
export const worksOnFiles = (agent: Pick<ConfiguredAgentSummary, 'total_knowledge_bases'>) =>
  agent.total_knowledge_bases === 0

export const agentAccessLabel = (
  agent: Pick<ConfiguredAgentSummary, 'readable_knowledge_bases' | 'total_knowledge_bases'>,
): string => (worksOnFiles(agent) ? 'Sur vos fichiers' : accessLabel(agent))

/** The title that goes with it: I can read none of the bases of the agent (FR-11). */
export const NO_READABLE_BASE_TITLE = "Vous n'avez accès à aucune base de cet assistant"

/** Whom to ask when I can read none of the bases of the agent (FR-11), which are never named. */
export function agentContactMessage({ is_owner, owner_name }: Owned): string {
  if (is_owner) {
    return "Cet assistant est à vous : demandez un accès à l'une de ses bases, ou choisissez-lui d'autres bases."
  }
  if (owner_name === null) {
    return "Cet assistant n'a plus de propriétaire. Contactez un administrateur de votre organisation pour demander un accès."
  }
  return `Contactez ${owner_name}, propriétaire de l'assistant, pour demander un accès.`
}

/**
 * What the empty conversation with an agent says first: the same words in its preview. The spaces
 * inside the quotation marks do not break: no mark is left alone at the end of a line.
 */
export function agentConversationTitle(name: string): string {
  return `Posez une question à «\u00a0${name}\u00a0»`
}

/** The agent of a conversation of the history (spec 014): a configured one keeps its own name. */
export function agentName({ kind, name }: HistoryEntry['agent']): string {
  return kind === 'configured' ? (name ?? 'Assistant non accessible') : builtinAgentLabel(kind)
}
