import { useCallback, useEffect, useState } from 'react'
import { ApiError, type ConfiguredAgentSummary, listConfiguredAgents } from '../../lib/api'

export type ConfiguredAgentsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; agents: ConfiguredAgentSummary[] }

export function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/**
 * The agents I may use, mine and those shared with me (`configured_agents:use`). `reload()` asks
 * again after a change, without hiding the list; `retry()` starts over after a failure.
 */
export function useConfiguredAgents(orgId: string) {
  const [state, setState] = useState<ConfiguredAgentsState>({ status: 'loading' })
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let mounted = true
    listConfiguredAgents(orgId).then(
      (agents) => mounted && setState({ status: 'ready', agents }),
      (error: unknown) => mounted && setState({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, version])

  const reload = useCallback(() => setVersion((v) => v + 1), [])
  const retry = useCallback(() => {
    setState({ status: 'loading' })
    reload()
  }, [reload])

  return { state, reload, retry }
}
