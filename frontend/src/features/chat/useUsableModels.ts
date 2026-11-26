import { useCallback, useEffect, useState } from 'react'
import { ApiError, type CatalogModel, listUsableModels } from '../../lib/api'

export type UsableModelsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /** `defaultModelId`: the organization's default if usable for this agent, else null. */
  | { status: 'ready'; models: CatalogModel[]; defaultModelId: string | null }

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

/**
 * Models usable for `agent` in the active organization (`agents:use`), and the model chosen for
 * the next conversation. The list only guides the user: the server decides again before any run
 * (FR-17). `reload()` is called for each new conversation.
 */
export function useUsableModels(orgId: string, agent: string) {
  const [state, setState] = useState<UsableModelsState>({ status: 'loading' })
  const [choice, setChoice] = useState<string | null>(null)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let mounted = true
    listUsableModels(orgId, agent)
      .then((usable) => {
        if (!mounted) return
        setState({
          status: 'ready',
          models: usable.models,
          defaultModelId: usable.default_model_id,
        })
      })
      .catch((error: unknown) => {
        if (mounted) setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' })
      })
    return () => {
      mounted = false
    }
  }, [orgId, agent, version])

  const reload = useCallback(() => {
    setState({ status: 'loading' })
    setChoice(null)
    setVersion((v) => v + 1)
  }, [])

  return { state, selected: resolve(state, choice), select: setChoice, reload }
}
