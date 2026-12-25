import { useCallback, useEffect, useState } from 'react'
import { type WorkflowSummary, deleteWorkflow, listWorkflows } from '../../lib/api'
import { codeOf } from '../agents/useConfiguredAgents'

export type WorkflowsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; workflows: WorkflowSummary[] }

const NONE: WorkflowsState = { status: 'ready', workflows: [] }

/**
 * The workflows I may launch, mine or shared with me (`is_owner`), with my runs that wait; never
 * asked for without `workflows:use` (`permitted`). `reload()` asks again without hiding the list;
 * `retry()` starts over after a failure; `remove()` deletes one, and throws the refusal.
 */
export function useWorkflows(orgId: string, permitted: boolean) {
  const [state, setState] = useState<WorkflowsState>({ status: 'loading' })
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (!permitted) return
    let mounted = true
    listWorkflows(orgId).then(
      (workflows) => mounted && setState({ status: 'ready', workflows }),
      (error: unknown) => mounted && setState({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, permitted, version])

  const reload = useCallback(() => setVersion((v) => v + 1), [])
  const retry = useCallback(() => {
    setState({ status: 'loading' })
    reload()
  }, [reload])
  const remove = useCallback(
    async (workflowId: string) => {
      await deleteWorkflow(orgId, workflowId)
      setState((shown) =>
        shown.status === 'ready'
          ? { ...shown, workflows: shown.workflows.filter((w) => w.id !== workflowId) }
          : shown,
      )
      reload()
    },
    [orgId, reload],
  )

  return { state: permitted ? state : NONE, reload, retry, remove }
}
