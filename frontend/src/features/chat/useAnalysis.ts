import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type AnalysisEvent,
  type AnalysisFinal,
  type AnalysisPlan,
  type AnalysisProgress,
  type ModelRef,
  type PartialAccess,
  type PlannedDocument,
  approveAnalysis,
  prepareAnalysis,
  refuseAnalysis,
  stopAnalysis,
} from '../../lib/api'
import { type Refusal, SPENDING_LIMIT, isSpendingRefusal, refusal, refusalOf } from './refusal'
import { isForbidden } from './useAgents'
import type { ConversationStart } from './useChat'
import { type Discussion, useDiscussion } from './useDiscussion'

export type AnalysisState =
  | { status: 'preparing'; progress: AnalysisProgress | null }
  /**
   * Waits for the person. `refusal`: why the last answer was refused, the plan still waiting.
   * `replacing`: another request was sent, which the server has not accepted yet.
   */
  | {
      status: 'planned'
      plan: AnalysisPlan
      busy: 'approving' | 'refusing' | 'replacing' | null
      refusal: Refusal | null
    }
  /** `documents`: those kept, in the order of the plan. */
  | {
      status: 'reading'
      documents: PlannedDocument[]
      progress: AnalysisProgress | null
      stopping: boolean
    }
  /** `conversationId`: the conversation of the stored result, to open its citations. */
  | {
      status: 'finished'
      documents: PlannedDocument[]
      final: AnalysisFinal
      conversationId: string
    }
  | { status: 'refused' }
  /** Another request took its place: this plan can no longer be approved (FR-5). */
  | { status: 'replaced' }
  | { status: 'stopped'; during: 'preparation' | 'analysis' }
  | ({ status: 'failed' } & Refusal)

/** A request, and what came of it. */
export interface AnalysisTurn {
  id: number
  request: string
  /** Some bases of the conversation are no longer readable. */
  partialAccess: PartialAccess | null
  /** FR-17: a fixed notice, whatever the request. */
  driveMayBeMissing: boolean
  state: AnalysisState
}

type Update = (turn: AnalysisTurn) => AnalysisTurn

/** The refusals after which the plan no longer waits: any other one lets the person try again. */
const PLAN_IS_OVER: readonly string[] = ['plan_not_pending', 'conversation_not_found']

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** Not an answer of the server: the connection was lost while the stream was open. */
const LOST = 'network_error'

/** The end told by an `error` event; only a spending limit comes with details (spec 013). */
function failedBy(ev: Extract<AnalysisEvent, { type: 'error' }>): AnalysisState {
  return { status: 'failed', ...refusal(ev.code, 'spending' in ev ? ev.spending : null) }
}

/** What an event changes, whatever the stream: the notices and the step in progress. */
function applyEvent(turn: AnalysisTurn, ev: AnalysisEvent): AnalysisTurn {
  if (ev.type === 'notice') {
    if (ev.code === 'drive_may_be_missing') return { ...turn, driveMayBeMissing: true }
    if (ev.code !== 'partial_access') return turn
    return { ...turn, partialAccess: { readable: ev.readable, total: ev.total } }
  }
  if (ev.type !== 'step') return turn
  const { state } = turn
  if (state.status !== 'preparing' && state.status !== 'reading') return turn
  const { type: _, ...progress } = ev
  return { ...turn, state: { ...state, progress } }
}

/**
 * One conversation with the Analyst in the organization `orgId` (spec 012, FR-4, FR-5, FR-14).
 * Each request prepares a plan; nothing is read before `approve`, which the server accepts once,
 * for the last plan only. The server alone decides: what is kept here is only what is shown.
 *
 * A stream that ends without a valid `plan` or `final`, and without an `error`, has failed: no
 * result is shown. The first end received is the one kept. Unmounting closes the stream, which ends
 * the analysis on the server.
 *
 * Spec 013: a request refused by a spending limit creates nothing and leaves the previous plan as it
 * was. `send` answers false when a limit stopped the request, so the caller keeps its text.
 */
export function useAnalysis(orgId: string, initial?: { id: string; model: ModelRef }, discussion?: Discussion) {
  const own = useDiscussion(initial?.id)
  const { current, begin, nextNumber, reset: forget } = discussion ?? own
  const inForge = discussion !== undefined
  const [turns, setTurns] = useState<AnalysisTurn[]>([])
  /** The conversation's model; null until the server started the conversation. */
  const [model, setModel] = useState<ModelRef | null>(initial?.model ?? null)
  /** Refused with 403 `permission_denied` (a role changed since the page was loaded). */
  const [forbidden, setForbidden] = useState(false)
  /** Why the last request was refused, when it left nothing in the thread. */
  const [refusedRequest, setRefusedRequest] = useState<Refusal | null>(null)
  /** The plan that may be answered: a ref, so a second click finds it already taken. */
  const waiting = useRef<{ turnId: number; plan: AnalysisPlan } | null>(null)
  /** The stream in progress; `analysisId` is null while preparing. */
  const running = useRef<{
    turnId: number
    analysisId: string | null
    abort: AbortController
    stopping: boolean
  } | null>(null)

  useEffect(() => () => running.current?.abort.abort(), [])

  const update = useCallback((turnId: number, fn: Update) => {
    setTurns((prev) => prev.map((turn) => (turn.id === turnId ? fn(turn) : turn)))
  }, [])
  const show = useCallback(
    (turnId: number, state: AnalysisState) => update(turnId, (turn) => ({ ...turn, state })),
    [update],
  )

  /** The plan the next request takes the place of: over, or back as it was. */
  const settleReplaced = useCallback((over: boolean) => {
    const settle = (turn: AnalysisTurn): AnalysisTurn => {
      const { state } = turn
      if (state.status !== 'planned' || state.busy !== 'replacing') return turn
      return { ...turn, state: over ? { status: 'replaced' } : { ...state, busy: null } }
    }
    setTurns((prev) => prev.map(settle))
  }, [])

  const send = useCallback(
    async (text: string, start?: ConversationStart): Promise<boolean> => {
      if (running.current !== null) return true
      const turnId = nextNumber()
      const abort = new AbortController()
      const run = { turnId, analysisId: null, abort, stopping: false }
      running.current = run
      const previous = waiting.current
      waiting.current = null
      setRefusedRequest(null)
      setTurns((prev) => [
        ...prev.map((turn): AnalysisTurn =>
          turn.state.status === 'planned'
            ? { ...turn, state: { ...turn.state, busy: 'replacing', refusal: null } }
            : turn,
        ),
        {
          id: turnId,
          request: text,
          partialAccess: null,
          driveMayBeMissing: false,
          state: { status: 'preparing', progress: null },
        },
      ])
      // An existing conversation keeps its model and its bases.
      const threadId = current()
      const options = inForge
        ? { ...start, threadId, forge: true }
        : threadId === undefined
          ? { ...start }
          : { threadId }
      let end: AnalysisState | null = null
      let accepted = false
      try {
        for await (const ev of prepareAnalysis(orgId, text, options, abort.signal)) {
          if (abort.signal.aborted) return true
          if (!accepted) settleReplaced(true)
          accepted = true
          const conversationId = current()
          if (ev.type === 'metadata') {
            begin(ev.thread_id)
            setModel(ev.model)
          } else if (ev.type === 'error') {
            end = failedBy(ev)
          } else if (ev.type === 'plan' && conversationId !== undefined) {
            const { type: _, ...plan } = ev
            end = { status: 'planned', plan, busy: null, refusal: null }
          } else if (
            // Nothing was approved: the only result is that there is nothing to read (FR-6).
            ev.type === 'final' &&
            ev.outcome === 'no_documents' &&
            conversationId !== undefined
          ) {
            const { type: _, ...final } = ev
            end = {
              status: 'finished',
              documents: [],
              final,
              conversationId,
            }
          } else {
            update(turnId, (turn) => applyEvent(turn, ev))
          }
          if (end !== null) break
        }
        end ??= { status: 'failed', code: 'agent_error' }
      } catch (error) {
        if (isAbort(error)) return true
        if (isSpendingRefusal(error)) {
          setTurns((prev) => prev.filter((turn) => turn.id !== turnId))
          settleReplaced(false)
          waiting.current = previous
          setRefusedRequest(refusalOf(error, LOST))
          return false
        }
        if (isForbidden(error)) setForbidden(true)
        end = { status: 'failed', ...refusalOf(error, LOST) }
      } finally {
        if (running.current === run) running.current = null
        settleReplaced(true)
      }
      if (abort.signal.aborted) return true
      if (end.status === 'planned') waiting.current = { turnId, plan: end.plan }
      show(turnId, end)
      return !(end.status === 'failed' && end.code === SPENDING_LIMIT)
    },
    [orgId, inForge, current, begin, nextNumber, settleReplaced, show, update],
  )

  /** After a refusal of the server: the plan waits again, or can no longer be used. */
  const refused = useCallback(
    (turnId: number, plan: AnalysisPlan, error: unknown) => {
      if (isForbidden(error)) setForbidden(true)
      const why = refusalOf(error, LOST)
      if (PLAN_IS_OVER.includes(why.code)) {
        show(turnId, { status: 'failed', ...why })
        return
      }
      waiting.current = { turnId, plan }
      show(turnId, { status: 'planned', plan, busy: null, refusal: why })
    },
    [show],
  )

  const approve = useCallback(
    async (documentIds: readonly string[]) => {
      const answered = waiting.current
      if (answered === null) return
      waiting.current = null
      setRefusedRequest(null)
      const { turnId, plan } = answered
      const abort = new AbortController()
      const run = { turnId, analysisId: plan.analysis_id, abort, stopping: false }
      running.current = run
      show(turnId, { status: 'planned', plan, busy: 'approving', refusal: null })
      const documents = plan.documents.filter((d) => documentIds.includes(d.document_id))
      let end: AnalysisState | null = null
      let opened = false
      try {
        const kept = documents.map((d) => d.document_id)
        for await (const ev of approveAnalysis(orgId, plan.analysis_id, kept, abort.signal)) {
          if (abort.signal.aborted) return
          if (!opened) {
            opened = true
            show(turnId, { status: 'reading', documents, progress: null, stopping: false })
          }
          const conversationId = current()
          if (ev.type === 'error') {
            end =
              ev.code === 'analysis_stopped'
                ? { status: 'stopped', during: 'analysis' }
                : failedBy(ev)
          } else if (ev.type === 'final' && conversationId !== undefined) {
            const { type: _, ...final } = ev
            end = { status: 'finished', documents, final, conversationId }
          } else {
            update(turnId, (turn) => applyEvent(turn, ev))
          }
          if (end !== null) break
        }
        end ??= { status: 'failed', code: 'agent_error' }
      } catch (error) {
        if (isAbort(error)) return
        if (!opened) {
          refused(turnId, plan, error)
          return
        }
        end = { status: 'failed', ...refusalOf(error, LOST) }
      } finally {
        if (running.current === run) running.current = null
      }
      if (!abort.signal.aborted) show(turnId, end)
    },
    [orgId, current, refused, show, update],
  )

  const refuse = useCallback(async () => {
    const answered = waiting.current
    if (answered === null) return
    waiting.current = null
    setRefusedRequest(null)
    const { turnId, plan } = answered
    show(turnId, { status: 'planned', plan, busy: 'refusing', refusal: null })
    try {
      await refuseAnalysis(orgId, plan.analysis_id)
      show(turnId, { status: 'refused' })
    } catch (error) {
      refused(turnId, plan, error)
    }
  }, [orgId, refused, show])

  /**
   * The route first: it stops the analysis even if the closing of the stream is not passed on by a
   * proxy. Then the stream, which cancels the call in progress. A result that came meanwhile was
   * already recorded: it is shown.
   */
  const stop = useCallback(async () => {
    const run = running.current
    if (run === null || run.stopping) return
    run.stopping = true
    if (run.analysisId !== null) {
      update(run.turnId, (turn) =>
        turn.state.status === 'reading'
          ? { ...turn, state: { ...turn.state, stopping: true } }
          : turn,
      )
      try {
        await stopAnalysis(orgId, run.analysisId)
      } catch {
        // Closing the stream, just below, ends the analysis too.
      }
      if (running.current !== run) return
    }
    running.current = null
    run.abort.abort()
    show(run.turnId, {
      status: 'stopped',
      during: run.analysisId === null ? 'preparation' : 'analysis',
    })
  }, [orgId, show, update])

  /** Takes an exchange that failed off the screen: it is asked again (spec 058). */
  const drop = useCallback((turnId: number) => {
    if (running.current === null) setTurns((prev) => prev.filter((turn) => turn.id !== turnId))
  }, [])

  const reset = useCallback(() => {
    running.current?.abort.abort()
    running.current = null
    waiting.current = null
    forget()
    setTurns([])
    setModel(null)
    setRefusedRequest(null)
  }, [forget])

  const last = turns.at(-1)?.state
  const isBusy =
    last?.status === 'preparing' ||
    last?.status === 'reading' ||
    (last?.status === 'planned' && last.busy !== null)

  return {
    turns,
    isBusy,
    model,
    forbidden,
    refusal: refusedRequest,
    send,
    approve,
    refuse,
    stop,
    drop,
    reset,
  }
}
