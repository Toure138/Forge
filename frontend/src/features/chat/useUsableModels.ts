import { useCallback, useEffect, useState } from 'react'
import { ApiError, type CatalogModel, listUsableModels } from '../../lib/api'

export type UsableModelsState =
  /** An agent with knowledge bases (`rag`) before any base is chosen: nothing is asked yet. */
  | { status: 'needs_bases' }
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /**
   * `defaultModelId`: the organization's default if usable here, else null. Spec 004 (FR-54,
   * FR-70): `confidentialScope` when a chosen base is confidential; `notPermittedForConfidential`,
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
 */
function resolve(state: UsableModelsState, choice: string | null): string | null {
  if (state.status !== 'ready') return null
  const ids = state.models.map((m) => m.id)
  if (choice !== null && ids.includes(choice)) return choice
  if (state.defaultModelId !== null && ids.includes(state.defaultModelId)) {
    return state.defaultModelId
  }
  return ids.length === 1 ? ids[0] : null
}

/** A new conversation may start only with a model chosen among the usable ones. */
export function canStartConversation(state: UsableModelsState, selected: string | null): boolean {
  return state.status === 'ready' && selected !== null
}

/** Base ids are UUIDs: a line break never occurs in one. */
const SEPARATOR = '\n'

/** The answer of the server to one request, identified by everything that defines it. */
interface Answer {
  key: string
  state: UsableModelsState
}

/**
 * Models usable for `agent` in the active organization (`agents:use`), and the model chosen for
 * the next conversation. The list only guides the user: the server decides again before any run
 * (FR-17). `reload()` is called for each new conversation.
 *
 * `knowledgeBaseIds` (spec 004): the bases chosen for a new conversation with the RAG agent; the
 * list is asked again whenever they change (their levels decide which models are permitted,
 * FR-54), and not at all while none is chosen. Omit it for an agent without knowledge bases.
 */
export function useUsableModels(
  orgId: string,
  agent: string,
  knowledgeBaseIds?: readonly string[],
) {
  const [answer, setAnswer] = useState<Answer | null>(null)
  const [choice, setChoice] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  // A stable key: the caller may give a new array with the same bases at each render.
  const basesKey = knowledgeBaseIds === undefined ? null : knowledgeBaseIds.join(SEPARATOR)
  const key = JSON.stringify([orgId, agent, basesKey, version])

  // Derived during render: no base chosen yet, or the answer to the current request, else loading.
  let state: UsableModelsState
  if (basesKey === '') state = { status: 'needs_bases' }
  else if (answer !== null && answer.key === key) state = answer.state
  else state = { status: 'loading' }

  useEffect(() => {
    if (basesKey === '') return
    let mounted = true
    listUsableModels(orgId, agent, basesKey === null ? undefined : basesKey.split(SEPARATOR))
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
  }, [orgId, agent, basesKey, key])

  const reload = useCallback(() => {
    setChoice(null)
    setVersion((v) => v + 1)
  }, [])

  return { state, selected: resolve(state, choice), select: setChoice, reload }
}
