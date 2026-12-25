import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type LaunchRequest,
  type WorkflowApproval,
  type WorkflowEvent,
  type WorkflowFinal,
  type WorkflowProgress,
  type WorkflowRun,
  type WorkflowRunStep,
  approveWorkflowRun,
  getWorkflowRun,
  launchWorkflow,
  refuseWorkflowRun,
  stopWorkflowRun,
} from '../../lib/api'
import { codeOf } from '../agents/useConfiguredAgents'

/**
 * How a run is over without a result to show here: answered or stopped by me, ended without me
 * (`ended_early`), out of time, cut by the server, finished already, or at work in another page.
 */
export type RunEnd =
  | 'refused'
  | 'stopped'
  | 'ended_early'
  | 'expired'
  | 'interrupted'
  | 'done'
  | 'elsewhere'

export type WorkflowRunState =
  /**
   * The run is being read. `again`: it was on the screen, where it was cut or unreadable. `cut`: its
   * stream was lost here, not only its reading.
   */
  | { status: 'opening'; again: boolean; cut: boolean }
  /** It could not be read: nothing is known of it, so nothing tells to launch it again. */
  | { status: 'unreachable'; code: string; cut: boolean }
  /** Its stream was lost here, and the server has not ended it yet: it is read again on demand. */
  | { status: 'unfinished' }
  | { status: 'working'; progress: WorkflowProgress | null; stopping: boolean }
  /**
   * The stream is over: the page may be closed. `refusal`: why the last answer was refused, the run
   * still waiting.
   */
  | {
      status: 'waiting'
      approval: WorkflowApproval
      busy: 'approving' | 'refusing' | 'reading' | null
      refusal: string | null
    }
  | { status: 'finished'; final: WorkflowFinal }
  | { status: 'over'; how: RunEnd }
  /** `stepIndex`: the step at work, if the failure tells it. */
  | { status: 'failed'; code: string; stepIndex: number | null }

/** A run of a workflow that waits for me, as the list of workflows tells it. */
export interface RunToOpen {
  workflowId: string
  /** The name of the workflow. */
  name: string
  runId: string
}

export interface FollowedRun {
  name: string
  /** Null until the server names it, first thing in the stream. */
  runId: string | null
  steps: WorkflowRunStep[]
  /** The step at work, or that waits: those before are done. */
  at: number
  state: WorkflowRunState
}

const WORKING: WorkflowRunState = { status: 'working', progress: null, stopping: false }

/** The refusals after which the run no longer waits: any other one lets the person try again. */
const NO_LONGER_WAITS: ReadonlySet<string> = new Set([
  'approval_closed',
  'approval_expired',
  'access_lost',
  'model_not_allowed',
])

/** The run of a workflow taken back, deleted or given to someone else: nothing tells which. */
const NO_LONGER_THERE = 'not_found'

/** What an event changes. */
function next(run: FollowedRun, ev: WorkflowEvent): FollowedRun {
  switch (ev.type) {
    case 'metadata': {
      const { run_id: runId, steps } = ev
      // The questions of « Demander » are already answered; after an approval, `at` is known.
      const first = steps.findIndex((step) => step.block !== 'ask')
      return { ...run, runId, steps, at: Math.max(run.at, first) }
    }
    case 'step': {
      const { type: _, ...progress } = ev
      const stopping = run.state.status === 'working' && run.state.stopping
      return { ...run, at: ev.step_index, state: { status: 'working', progress, stopping } }
    }
    case 'approval':
      return opened(run, ev)
    case 'final': {
      const { type: _, ...final } = ev
      return { ...run, state: { status: 'finished', final } }
    }
    case 'error': {
      const { code, step_index: stepIndex } = ev
      const byMe = run.state.status === 'working' && run.state.stopping
      const state: WorkflowRunState =
        code === 'run_stopped'
          ? { status: 'over', how: byMe ? 'stopped' : 'ended_early' }
          : { status: 'failed', code, stepIndex }
      return { ...run, at: stepIndex ?? run.at, state }
    }
    case 'notice':
    case 'done':
      return run
  }
}

/** The run as the server tells it: it may no longer wait since the list was read. */
function opened(run: FollowedRun, read: WorkflowRun): FollowedRun {
  const { state } = run
  const cut = (state.status === 'opening' || state.status === 'unreachable') && state.cut
  return { ...run, steps: read.steps, at: read.step_index, state: stateOf(read, cut) }
}

function stateOf(
  { status, approval, ended_reason, step_index }: WorkflowRun,
  cut: boolean,
): WorkflowRunState {
  switch (status) {
    case 'waiting':
      return approval === null
        ? { status: 'unreachable', code: 'unknown', cut }
        : { status: 'waiting', approval, busy: null, refusal: null }
    case 'failed':
      return { status: 'failed', code: ended_reason ?? 'agent_error', stepIndex: step_index }
    case 'running':
      return cut ? { status: 'unfinished' } : { status: 'over', how: 'elsewhere' }
    case 'completed':
    case 'empty':
      return { status: 'over', how: 'done' }
    case 'refused':
    case 'stopped':
    case 'expired':
    case 'interrupted':
      return { status: 'over', how: status }
  }
}

/**
 * One run of a workflow (spec 018, FR-15 to FR-18): from its launch, or from the moment when it is
 * opened again (`toOpen`), to its end. The server alone decides: what is kept here is only what is
 * shown. A stream that ends without a wait, a result nor an error says nothing of the run: it is
 * read again before anything is told, since launching twice is paying twice (spec 020, FR-22).
 * Unmounting closes the stream, which stops the run on the server; a run that waits is kept by it.
 */
export function useWorkflowRun(orgId: string, toOpen: RunToOpen | null) {
  const [run, setRun] = useState<FollowedRun | null>(() =>
    toOpen === null
      ? null
      : {
          name: toOpen.name,
          runId: toOpen.runId,
          steps: [],
          at: 0,
          state: { status: 'opening', again: false, cut: false },
        },
  )
  /** What is shown, for what is decided between two renderings: an answer is given once. */
  const latest = useRef(run)
  const stream = useRef<AbortController | null>(null)
  useEffect(() => () => stream.current?.abort(), [])

  const show = useCallback((changed: FollowedRun | null) => {
    latest.current = changed
    setRun(changed)
  }, [])

  /** An answer refused: the run still waits, unless the refusal says that it does not. */
  const refused = useCallback(
    (asked: FollowedRun, error: unknown) => {
      if (latest.current !== asked) return
      const code = codeOf(error)
      // `agent_error` would tell to launch again: this run was not touched.
      const refusal = code === 'agent_error' ? 'unknown' : code
      if (code === NO_LONGER_THERE) {
        show({ ...asked, state: { status: 'over', how: 'ended_early' } })
      } else if (NO_LONGER_WAITS.has(code)) {
        show({ ...asked, state: { status: 'failed', code, stepIndex: null } })
      } else if (asked.state.status === 'waiting') {
        show({ ...asked, state: { ...asked.state, busy: null, refusal } })
      } else {
        const cut = asked.state.status === 'opening' && asked.state.cut
        show({ ...asked, state: { status: 'unreachable', code: refusal, cut } })
      }
    },
    [show],
  )

  /** Reads the run again, with my rights of the moment. */
  const read = useCallback(
    async (asked: FollowedRun) => {
      if (asked.runId === null) return
      try {
        const found = await getWorkflowRun(orgId, asked.runId)
        if (latest.current === asked) show(opened(asked, found))
      } catch (error) {
        refused(asked, error)
      }
    },
    [orgId, refused, show],
  )
  useEffect(() => {
    if (latest.current?.state.status === 'opening') void read(latest.current)
  }, [read])

  const readAgain = useCallback(
    (shown: FollowedRun, cut: boolean) => {
      const asked: FollowedRun = { ...shown, state: { status: 'opening', again: true, cut } }
      show(asked)
      void read(asked)
    },
    [read, show],
  )

  /**
   * Follows a stream to its end. Resolves once it is open; before, throws the refusal of the
   * server, which changed nothing.
   */
  const follow = useCallback(
    async (from: FollowedRun, open: (signal: AbortSignal) => AsyncGenerator<WorkflowEvent>) => {
      const abort = new AbortController()
      stream.current = abort
      /** Whether this stream still is the one that is shown. */
      const isShown = () => stream.current === abort && !abort.signal.aborted
      /** The end of the run is known: what follows, if anything, changes nothing. */
      let over = false
      const receive = (shown: FollowedRun, ev: WorkflowEvent) => {
        const changed = next(shown, ev)
        over = changed.state.status !== 'working'
        if (isShown()) show(changed)
      }
      /** The stream was lost. Only a run that it did not name has failed, for what is known here. */
      const lose = (code: 'agent_error' | 'network_error') => {
        if (!isShown()) return
        const shown = latest.current ?? from
        if (shown.runId !== null) return readAgain(shown, true)
        show({ ...shown, state: { status: 'failed', code, stepIndex: null } })
      }
      const events = open(abort.signal)
      const rest = async () => {
        for await (const ev of events) {
          if (!isShown()) return
          receive(latest.current ?? from, ev)
          if (over) return
        }
        lose('agent_error')
      }

      try {
        const first = await events.next()
        if (first.done === true) return lose('agent_error')
        receive(from, first.value)
      } catch (error) {
        if (error instanceof ApiError) {
          if (stream.current === abort) stream.current = null
          throw error
        }
        return lose('network_error')
      }
      if (!over) rest().catch(() => lose('network_error'))
    },
    [readAgain, show],
  )

  const launch = useCallback(
    (workflowId: string, name: string, request: LaunchRequest): Promise<void> =>
      follow({ name, runId: null, steps: [], at: 0, state: WORKING }, (signal) =>
        launchWorkflow(orgId, workflowId, request, signal),
      ),
    [orgId, follow],
  )

  /** The run that waits for an answer, marked busy; null if there is none, or one on its way. */
  const take = useCallback(
    (busy: 'approving' | 'refusing' | 'reading') => {
      const shown = latest.current
      if (shown?.state.status !== 'waiting' || shown.state.busy !== null) return null
      const asked: FollowedRun = { ...shown, state: { ...shown.state, busy, refusal: null } }
      show(asked)
      return asked
    },
    [show],
  )

  /** `documentIds`: for a list, the documents kept; for a text, null. */
  const approve = useCallback(
    async (documentIds: string[] | null) => {
      const asked = take('approving')
      if (asked === null || asked.runId === null) return
      const { runId, at } = asked
      const approval = {
        step_index: at,
        ...(documentIds !== null && { document_ids: documentIds }),
      }
      try {
        await follow({ ...asked, at: at + 1, state: WORKING }, (signal) =>
          approveWorkflowRun(orgId, runId, approval, signal),
        )
      } catch (error) {
        refused(asked, error)
      }
    },
    [orgId, follow, refused, take],
  )

  const refuse = useCallback(async () => {
    const asked = take('refusing')
    if (asked === null || asked.runId === null) return
    try {
      await refuseWorkflowRun(orgId, asked.runId)
      show({ ...asked, state: { status: 'over', how: 'refused' } })
    } catch (error) {
      refused(asked, error)
    }
  }, [orgId, refused, show, take])

  /** What waits could not be shown, the run could not be read, or it was cut and is not over. */
  const retry = useCallback(() => {
    const shown = latest.current
    if (shown?.state.status === 'unreachable') return readAgain(shown, shown.state.cut)
    if (shown?.state.status === 'unfinished') return readAgain(shown, true)
    const asked = take('reading')
    if (asked !== null) void read(asked)
  }, [read, readAgain, take])

  /**
   * The route first: it stops the run even if the closing of the stream is not passed on by a
   * proxy. Then the stream, which cancels the call in progress.
   */
  const stop = useCallback(async () => {
    const shown = latest.current
    if (shown?.state.status !== 'working' || shown.state.stopping) return
    show({ ...shown, state: { ...shown.state, stopping: true } })
    if (shown.runId !== null) {
      try {
        await stopWorkflowRun(orgId, shown.runId)
      } catch (error) {
        // Over meanwhile: its end, perhaps a result already paid for, is on its way.
        if (codeOf(error) === 'approval_closed') return
        // Closing the stream, just below, stops a run at work too; one that waits still does.
        if (latest.current?.state.status !== 'working') return
      }
    }
    stream.current?.abort()
    stream.current = null
    show({ ...(latest.current ?? shown), state: { status: 'over', how: 'stopped' } })
  }, [orgId, show])

  /** Back to the launch: nothing of this run is kept. */
  const forget = useCallback(() => show(null), [show])

  return { run, launch, approve, refuse, retry, stop, forget }
}
