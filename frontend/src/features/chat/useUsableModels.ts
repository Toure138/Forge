import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  type CatalogModel,
  type UsableModels,
  listConfiguredAgentModels,
  listTrialModels,
  listUsableModels,
  listWorkflowModels,
} from '../../lib/api'
import type { AgentTarget } from './useChat'

/** What the models are for: a conversation, or the launch of a workflow (spec 020, R7). */
type ModelTarget = AgentTarget | { kind: 'workflow'; id: string }

export type UsableModelsState =
  /** An agent with knowledge bases (`rag`) before any base is chosen: nothing is asked yet. */
  | { status: 'needs_bases' }
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /**
   * `defaultModelId`: the default (the agent's, else the organization's) if usable here, else
   * null. Spec 004 (FR-54, FR-70): `confidentialScope` when a chosen base is confidential; `notPermittedForConfidential`,
   * the models left out by that rule alone (for the explanation). False and empty otherwise.
   */
  | {
      status: 'ready'
      models: CatalogModel[]
      defaultModelId: string | null
      confidentialScope: boolean
      notPermittedForConfidential: CatalogModel[]
    }

/**
 * The model of a new conversation: the user's choice if still in the list, else the default, else
 * the only usable model (shown without a choice, FR-32), else none (the user must choose: FR-25).
 * With a configured agent or a workflow, the only model left never replaces its default by itself
 * (spec 009, FR-13: no fallback).
 */
function resolve(
  state: UsableModelsState,
  choice: string | null,
  kind: ModelTarget['kind'],
): string | null {
  if (state.status !== 'ready') return null
  const ids = state.models.map((m) => m.id)
  if (choice !== null && ids.includes(choice)) return choice
  if (hasDefault(state)) return state.defaultModelId
  return ids.length === 1 && kind === 'builtin' ? ids[0] : null
}

function hasDefault(state: Extract<UsableModelsState, { status: 'ready' }>): boolean {
  return state.models.some((m) => m.id === state.defaultModelId)
}

/** A new conversation may start only with a model chosen among the usable ones. */
export function canStartConversation(state: UsableModelsState, selected: string | null): boolean {
  return state.status === 'ready' && selected !== null
}

/** Base ids are UUIDs: a line break never occurs in one. */
const SEPARATOR = '\n'

/** The bases of a configured agent, or of a workflow, are known by the server. */
function listModels(
  orgId: string,
  kind: ModelTarget['kind'],
  target: string,
  bases: string[] | undefined,
  toolServerId?: string,
  confidentialFile?: boolean,
): Promise<UsableModels> {
  switch (kind) {
    case 'builtin':
      return listUsableModels(orgId, target, bases, toolServerId, confidentialFile)
    case 'configured':
      return listConfiguredAgentModels(orgId, target, confidentialFile)
    case 'trial':
      return listTrialModels(orgId, target)
    case 'workflow':
      return listWorkflowModels(orgId, target)
  }
}

/** The answer of the server to one request, identified by everything that defines it. */
interface Answer {
  key: string
  state: UsableModelsState
}

/**
 * Models usable for `target` in the active organization, and the model chosen for the next
 * conversation; `mustChoose` when a configured agent has no usable default (spec 009). The list only
 * guides the user: the server decides again before any run (FR-17). `reload()` is called for each new conversation.
 *
 * `knowledgeBaseIds` (spec 004): the bases chosen for a new conversation with the RAG agent; the
 * list is asked again whenever they change (their levels decide which models are permitted,
 * FR-54), and not at all while none is chosen. Omit it for an agent without knowledge bases.
 *
 * `confidentialFile` (spec 017, FR-19): given when a file starts the conversation, true when it is
 * confidential; no base is then needed.
 */
export function useUsableModels(
  orgId: string,
  target: ModelTarget,
  knowledgeBaseIds?: readonly string[],
  toolServerId?: string,
  confidentialFile?: boolean,
) {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [choice, setChoice] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  // A stable key: the caller may give a new array with the same bases at each render.
  const basesKey = knowledgeBaseIds === undefined ? null : knowledgeBaseIds.join(SEPARATOR)
  // The same for the target, by its two parts.
  const { kind } = target
  const id = target.kind === 'builtin' ? target.name : target.id
  const key = JSON.stringify([
    orgId,
    kind,
    id,
    basesKey,
    toolServerId,
    confidentialFile,
    version,
  ])
  const needsBases = basesKey === '' && confidentialFile === undefined

  // Derived during render: no base chosen yet, or the answer to the current request, else loading.
  let state: UsableModelsState
  if (needsBases) state = { status: 'needs_bases' }
  else if (answer !== null && answer.key === key) state = answer.state
  else state = { status: 'loading' }

  useEffect(() => {
    if (needsBases) return
    let mounted = true
    const bases = basesKey === '' ? [] : basesKey?.split(SEPARATOR)
    listModels(orgId, kind, id, bases, toolServerId, confidentialFile)
      .then((usable) => {
        if (!mounted) return
        setAnswer({
          key,
          state: {
            status: 'ready',
            models: usable.models,
            defaultModelId: usable.default_model_id,
            confidentialScope: usable.confidential_scope,
            notPermittedForConfidential: usable.not_permitted_for_confidential,
          },
        })
      })
      .catch((error: unknown) => {
        if (!mounted) return
        const code = error instanceof ApiError ? error.code : 'unknown'
        setAnswer({ key, state: { status: 'error', code } })
      })
    return () => {
      mounted = false
    }
  }, [orgId, kind, id, basesKey, needsBases, toolServerId, confidentialFile, key])

  const reload = useCallback(() => {
    setChoice(null)
    setVersion((v) => v + 1)
  }, [])

  return {
    state,
    selected: resolve(state, choice, kind),
    mustChoose: (kind === 'configured' || kind === 'trial') && state.status === 'ready' && !hasDefault(state),
    select: setChoice,
    reload,
  }
}
