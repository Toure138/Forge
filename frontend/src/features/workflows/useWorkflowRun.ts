import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type LaunchRequest,
  type WorkflowApproval,
  type WorkflowErrorCode,
  type WorkflowEvent,
  type WorkflowFinal,
  type WorkflowProgress,
  type WorkflowRunStep,
  launchWorkflow,
} from '../../lib/api'

export type WorkflowRunState =
  | { status: 'working'; progress: WorkflowProgress | null }
  /** The stream is over: the page may be closed. */
  | { status: 'waiting'; stepIndex: number; approval: WorkflowApproval }
  | { status: 'finished'; final: WorkflowFinal }
  | { status: 'failed'; code: WorkflowErrorCode | 'network_error'; stepIndex: number | null }

/** A run, from its launch. */
export interface FollowedRun {
  /** The name of its workflow, when it was launched. */
  name: string
  runId: string | null
  steps: WorkflowRunStep[]
  state: WorkflowRunState
}

function next(run: FollowedRun, ev: WorkflowEvent): FollowedRun {
  switch (ev.type) {
    case 'metadata':
      return { ...run, runId: ev.run_id, steps: ev.steps }
    case 'step': {
      const { type: _, ...progress } = ev
      return { ...run, state: { status: 'working', progress } }
    }
    case 'approval':
      return {
        ...run,
        state: { status: 'waiting', stepIndex: ev.step_index, approval: ev.approval },
      }
    case 'final': {
      const { type: _, ...final } = ev
      return { ...run, state: { status: 'finished', final } }
    }
    case 'error':
      return { ...run, state: { status: 'failed', code: ev.code, stepIndex: ev.step_index } }
    case 'notice':
    case 'done':
      return run
  }
}

/**
 * One run of a workflow (spec 018), followed from its launch. A stream that ends without a wait, a
 * result nor an error has failed. Unmounting closes the stream, which stops the run on the server.
 */
export function useWorkflowRun(orgId: string) {
  const [run, setRun] = useState<FollowedRun | null>(null)
  const stream = useRef<AbortController | null>(null)
  useEffect(() => () => stream.current?.abort(), [])

  /** Resolves once the run has started; throws the refusal of the server, which created nothing. */
  const launch = useCallback(
    async (workflowId: string, name: string, request: LaunchRequest): Promise<void> => {
      const abort = new AbortController()
      stream.current = abort
      const events = launchWorkflow(orgId, workflowId, request, abort.signal)
      let followed: FollowedRun = {
        name,
        runId: null,
        steps: [],
        state: { status: 'working', progress: null },
      }
      const show = (changed: FollowedRun) => {
        followed = changed
        if (!abort.signal.aborted) setRun(changed)
      }
      const fail = (code: 'agent_error' | 'network_error') =>
        show({ ...followed, state: { status: 'failed', code, stepIndex: null } })
      const follow = async () => {
        for await (const ev of events) {
          show(next(followed, ev))
          if (followed.state.status !== 'working') return
        }
        fail('agent_error')
      }

      try {
        const first = await events.next()
        if (first.done === true) return fail('agent_error')
        show(next(followed, first.value))
      } catch (error) {
        if (error instanceof ApiError) throw error
        return fail('network_error')
      }
      if (followed.state.status === 'working') follow().catch(() => fail('network_error'))
    },
    [orgId],
  )

  return { run, launch }
}
