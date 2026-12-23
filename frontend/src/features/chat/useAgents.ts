import { useCallback, useEffect, useState } from 'react'
import {
  type AgentInfo,
  ApiError,
  type ConfiguredAgentSummary,
  listAgents,
  listConfiguredAgents,
} from '../../lib/api'

export type AgentsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /**
   * `configured`: the agents I may use, mine and those shared with me (spec 009). `builtin`: the
   * agents of Forge. Null when they are not permitted: not asked for, or refused by the server.
   */
  | { status: 'ready'; configured: ConfiguredAgentSummary[] | null; builtin: AgentInfo[] | null }

export function isForbidden(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403 && error.code === 'permission_denied'
}

/** The list, or null when it is refused with 403 (e.g. a role changed since the page was loaded). */
async function unlessForbidden<T>(list: Promise<T[]>): Promise<T[] | null> {
  try {
    return await list
  } catch (error) {
    if (isForbidden(error)) return null
    throw error
  }
}

interface Permitted {
  /** `configured_agents:use`. */
  configured: boolean
  /** `agents:use`. */
  builtin: boolean
}

/**
 * The agents of the active organization; a list that is not permitted is never asked for.
 * `reload()` asks again without hiding the lists shown, which stay as they are if it fails.
 */
export function useAgents(orgId: string, { configured, builtin }: Permitted) {
  const [state, setState] = useState<AgentsState>({ status: 'loading' })
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let mounted = true
    Promise.all([
      configured ? unlessForbidden(listConfiguredAgents(orgId)) : null,
      builtin ? unlessForbidden(listAgents(orgId)) : null,
    ]).then(
      ([shared, own]) => {
        if (mounted) setState({ status: 'ready', configured: shared, builtin: own })
      },
      (error: unknown) => {
        if (!mounted) return
        const code = error instanceof ApiError ? error.code : 'unknown'
        setState((shown) => (shown.status === 'ready' ? shown : { status: 'error', code }))
      },
    )
    return () => {
      mounted = false
    }
  }, [orgId, configured, builtin, version])

  const reload = useCallback(() => setVersion((v) => v + 1), [])

  return { state, reload }
}
