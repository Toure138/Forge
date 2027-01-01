import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type MissionEvent,
  type MissionFinal,
  type MissionProblem,
  type MissionRevision,
  type MissionSending,
  type MissionTaskState,
  type MissionView,
  type ModelRef,
  type PartialAccess,
  answerSending,
  approveMission,
  getMission,
  prepareMission,
  refuseMission,
  stopMission,
} from '../../lib/api'
import { type Refusal, SPENDING_LIMIT, isSpendingRefusal, refusal, refusalOf } from './refusal'
import { isForbidden } from './useAgents'
import type { ConversationStart } from './useChat'
import { type Discussion, useDiscussion } from './useDiscussion'

export type MissionState =
  /** A Mission of the history that still waits, read again: only the server knows its offer. */
  | { status: 'resuming' }
  | { status: 'preparing' }
  /** Waits for the plan to be approved. `refusal` and `replacing`: as for the Analyst. */
  | {
      status: 'planned'
      mission: MissionView
      busy: 'approving' | 'refusing' | 'replacing' | null
      refusal: Refusal | null
    }
  /** Nothing to approve: questions to answer, or why there is no plan. */
  | { status: 'answered'; mission: MissionView }
  /** `states`: of the tasks of the plan, then of the revisions. `reads`: for each task « Lire » at
   * work, its documents. */
  | {
      status: 'running'
      mission: MissionView
      states: MissionTaskState[]
      revisions: MissionRevision[]
      reads: Readonly<Record<number, { done: number; total: number }>>
      /** The tasks done once again, by a stronger model (spec 038, FR-8). */
      redone: readonly number[]
      asked: AskedSending | null
      stopping: boolean
    }
  | {
      status: 'finished'
      mission: MissionView
      revisions: readonly MissionRevision[]
      redone: readonly number[]
      final: MissionFinal
      conversationId: string
    }
  | { status: 'refused' }
  | { status: 'replaced' }
  | { status: 'stopped'; during: 'preparation' | 'mission' }
  | ({ status: 'failed'; problems: MissionProblem[] } & Refusal)

/**
 * The last thing that the Mission asked (specs 037, 044: `MissionSending`), and what became of it:
 * `left` and `kept` were chosen here; `unanswered`: it went on without; `over`: it no longer waits,
 * and an answer whose confirmation was lost may have reached it.
 */
export interface AskedSending {
  sending: MissionSending
  answer: 'waiting' | 'sending' | 'left' | 'kept' | 'unanswered' | 'over'
  error: Refusal | null
}

export interface MissionTurn {
  id: number
  request: string
  partialAccess: PartialAccess | null
  driveMayBeMissing: boolean
  state: MissionState
}

/** A conversation opened again; `waiting`: its last Mission, when it still waits. */
export interface MissionStart {
  id: string
  model: ModelRef
  /** Forge chose the models (spec 038). */
  automatic: boolean
  waiting: { missionId: string; request: string } | null
}

type Update = (turn: MissionTurn) => MissionTurn

const PLAN_IS_OVER: readonly string[] = ['plan_not_pending', 'conversation_not_found']
const LOST = 'network_error'
const NO_PLAN: { turnId: number; mission: MissionView } | null = null

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

function failed(why: Refusal, problems: MissionProblem[] = []): MissionState {
  return { status: 'failed', ...why, problems }
}

function failedBy(ev: Extract<MissionEvent, { type: 'error' }>): MissionState {
  return ev.code === SPENDING_LIMIT
    ? failed(refusal(ev.code, ev.spending))
    : failed(refusal(ev.code), ev.problems)
}

function stateOf(mission: MissionView): MissionState {
  return mission.status === 'pending'
    ? { status: 'planned', mission, busy: null, refusal: null }
    : { status: 'answered', mission }
}

function withAsked(
  turn: MissionTurn,
  sendingId: string,
  change: (asked: AskedSending) => AskedSending,
): MissionTurn {
  const { state } = turn
  if (state.status !== 'running' || state.asked?.sending.sending_id !== sendingId) return turn
  return { ...turn, state: { ...state, asked: change(state.asked) } }
}

function applyEvent(turn: MissionTurn, ev: MissionEvent): MissionTurn {
  if (ev.type === 'notice') {
    if (ev.code === 'drive_may_be_missing') return { ...turn, driveMayBeMissing: true }
    if (ev.code !== 'partial_access') return turn
    return { ...turn, partialAccess: { readable: ev.readable, total: ev.total } }
  }
  const { state } = turn
  if (ev.type === 'revision' && state.status === 'running') {
    const { type: _, ...revision } = ev
    const states = [...state.states, ...ev.added.map((): MissionTaskState => 'waiting')]
    return { ...turn, state: { ...state, states, revisions: [...state.revisions, revision] } }
  }
  if (ev.type === 'sending' && state.status === 'running') {
    const { type: _, ...sending } = ev
    return { ...turn, state: { ...state, asked: { sending, answer: 'waiting', error: null } } }
  }
  if (ev.type === 'sending_over') {
    return withAsked(turn, ev.sending_id, (asked) =>
      asked.answer === 'waiting'
        ? { ...asked, answer: asked.error === null ? 'unanswered' : 'over', error: null }
        : asked,
    )
  }
  if (ev.type !== 'step' || ev.task === null || state.status !== 'running') return turn
  const { task, documents_read: done, documents_total: total } = ev
  if (task >= state.states.length) return turn
  const states = state.states.map((known, place) => (place === task ? ev.state : known))
  const { [task]: _, ...others } = state.reads
  const reads = done === null || total === null ? others : { ...others, [task]: { done, total } }
  const redone = ev.redone ? [...state.redone, task] : state.redone
  return { ...turn, state: { ...state, states, reads, redone } }
}

/**
 * One conversation with the agent « Mission » in the organization `orgId` (spec 033): each message
 * prepares a plan, answers its questions or corrects it; nothing runs before `approve`, which names
 * the offer shown. The server alone decides.
 *
 * As `useAnalysis`, with two differences: a plan is replaced only by what a new preparation gives
 * (one that fails, or is stopped, leaves it waiting), and an offer that changed is read again.
 */
export function useMission(orgId: string, initial?: MissionStart, discussion?: Discussion) {
  const own = useDiscussion(initial?.id)
  const { current, begin, nextNumber, reset: forget } = discussion ?? own
  const inForge = discussion !== undefined
  const [turns, setTurns] = useState<MissionTurn[]>(() =>
    initial?.waiting ? [newTurn(0, initial.waiting.request, { status: 'resuming' })] : [],
  )
  const [model, setModel] = useState<ModelRef | null>(initial?.model ?? null)
  const [forbidden, setForbidden] = useState(false)
  const [refusedRequest, setRefusedRequest] = useState<Refusal | null>(null)
  /** The plan that may be answered: a ref, so a second click finds it already taken. */
  const waiting = useRef(NO_PLAN)
  /** The stream in progress; `missionId` is null while preparing, `previous` still waiting then. */
  const running = useRef<{
    turnId: number
    missionId: string | null
    previous: typeof waiting.current
    abort: AbortController
    stopping: boolean
  } | null>(null)

  useEffect(() => () => running.current?.abort.abort(), [])

  const update = useCallback((turnId: number, fn: Update) => {
    setTurns((prev) => prev.map((turn) => (turn.id === turnId ? fn(turn) : turn)))
  }, [])
  const show = useCallback(
    (turnId: number, state: MissionState) => {
      if (state.status === 'planned' && state.busy === null) {
        waiting.current = { turnId, mission: state.mission }
      }
      update(turnId, (turn) => ({ ...turn, state }))
    },
    [update],
  )

  const resumed = initial?.waiting?.missionId
  useEffect(() => {
    if (resumed === undefined) return
    let active = true
    getMission(orgId, resumed)
      .then((mission) => active && show(0, stateOf(mission)))
      .catch((error: unknown) => active && show(0, failed(refusalOf(error, LOST))))
    return () => {
      active = false
    }
  }, [orgId, resumed, show])

  /** The plan that waited: replaced, or back as it was. */
  const settle = useCallback((run: { previous: typeof waiting.current }, over: boolean) => {
    if (!over) waiting.current = run.previous
    setTurns((prev) =>
      prev.map((turn): MissionTurn => {
        const { state } = turn
        if (state.status !== 'planned' || state.busy !== 'replacing') return turn
        return { ...turn, state: over ? { status: 'replaced' } : { ...state, busy: null } }
      }),
    )
  }, [])

  const send = useCallback(
    async (text: string, start?: ConversationStart): Promise<boolean> => {
      if (running.current !== null) return true
      const turnId = nextNumber()
      const abort = new AbortController()
      const run = {
        turnId,
        missionId: null,
        previous: waiting.current,
        abort,
        stopping: false,
      }
      running.current = run
      waiting.current = null
      setRefusedRequest(null)
      setTurns((prev) => [
        ...prev.map(
          (turn): MissionTurn =>
            turn.state.status === 'planned'
              ? { ...turn, state: { ...turn.state, busy: 'replacing', refusal: null } }
              : turn,
        ),
        newTurn(turnId, text, { status: 'preparing' }),
      ])
      const threadId = current()
      const options = inForge
        ? { ...start, threadId, forge: true }
        : threadId === undefined
          ? { ...start }
          : { threadId }
      let end: MissionState | null = null
      let replaced = false
      try {
        for await (const ev of prepareMission(orgId, text, options, abort.signal)) {
          if (abort.signal.aborted) return true
          if (ev.type === 'metadata') {
            begin(ev.thread_id)
            setModel(ev.model)
          } else if (ev.type === 'error') {
            end = failedBy(ev)
          } else if (ev.type === 'mission') {
            replaced = true
            end = stateOf(ev.mission)
          } else {
            update(turnId, (turn) => applyEvent(turn, ev))
          }
          if (end !== null) break
        }
        end ??= failed({ code: 'agent_error' })
      } catch (error) {
        if (isAbort(error)) return true
        if (isSpendingRefusal(error)) {
          setTurns((prev) => prev.filter((turn) => turn.id !== turnId))
          setRefusedRequest(refusalOf(error, LOST))
          return false
        }
        if (isForbidden(error)) setForbidden(true)
        end = failed(refusalOf(error, LOST))
      } finally {
        // Else it was stopped, or the conversation left.
        if (running.current === run) {
          running.current = null
          settle(run, replaced)
        }
      }
      if (abort.signal.aborted) return true
      show(turnId, end)
      return !(end.status === 'failed' && end.code === SPENDING_LIMIT)
    },
    [orgId, inForge, current, begin, nextNumber, settle, show, update],
  )

  /** After a refusal of the server: the plan waits again, as it is now, or is over. */
  const refused = useCallback(
    async (turnId: number, mission: MissionView, error: unknown) => {
      if (isForbidden(error)) setForbidden(true)
      const why = refusalOf(error, LOST)
      if (PLAN_IS_OVER.includes(why.code)) {
        show(turnId, failed(why))
        return
      }
      let now = mission
      if (why.code === 'mission_changed') {
        try {
          now = await getMission(orgId, mission.mission_id)
        } catch (unread) {
          show(turnId, failed(refusalOf(unread, LOST)))
          return
        }
        if (now.status !== 'pending') {
          show(turnId, stateOf(now))
          return
        }
      }
      show(turnId, { status: 'planned', mission: now, busy: null, refusal: why })
    },
    [orgId, show],
  )

  const approve = useCallback(async () => {
    const answered = waiting.current
    const offer = answered?.mission.offer
    if (answered === null || !offer) return
    waiting.current = null
    setRefusedRequest(null)
    const { turnId, mission } = answered
    const missionId = mission.mission_id
    const abort = new AbortController()
    const run = { turnId, missionId, previous: null, abort, stopping: false }
    running.current = run
    show(turnId, { status: 'planned', mission, busy: 'approving', refusal: null })
    let end: MissionState | null = null
    let opened = false
    const revisions: MissionRevision[] = []
    const redone: number[] = []
    try {
      for await (const ev of approveMission(orgId, missionId, offer.fingerprint, abort.signal)) {
        if (abort.signal.aborted) return
        if (!opened) {
          opened = true
          const states = mission.tasks.map((task) => task.state)
          show(turnId, {
            status: 'running',
            mission,
            states,
            revisions: [],
            reads: {},
            redone: [],
            asked: null,
            stopping: false,
          })
        }
        const conversationId = current()
        if (ev.type === 'error') {
          end =
            ev.code === 'mission_stopped' ? { status: 'stopped', during: 'mission' } : failedBy(ev)
        } else if (ev.type === 'final' && conversationId !== undefined) {
          const { type: _, ...final } = ev
          end = {
            status: 'finished',
            mission,
            revisions,
            redone,
            final,
            conversationId,
          }
        } else {
          if (ev.type === 'revision') revisions.push(ev)
          if (ev.type === 'step' && ev.task !== null && ev.redone) redone.push(ev.task)
          update(turnId, (turn) => applyEvent(turn, ev))
        }
        if (end !== null) break
      }
      end ??= failed({ code: 'agent_error' })
    } catch (error) {
      if (isAbort(error)) return
      if (!opened) {
        await refused(turnId, mission, error)
        return
      }
      end = failed(refusalOf(error, LOST))
    } finally {
      if (running.current === run) running.current = null
    }
    if (!abort.signal.aborted) show(turnId, end)
  }, [orgId, current, refused, show, update])

  const refuse = useCallback(async () => {
    const answered = waiting.current
    if (answered === null) return
    waiting.current = null
    setRefusedRequest(null)
    const { turnId, mission } = answered
    show(turnId, { status: 'planned', mission, busy: 'refusing', refusal: null })
    try {
      await refuseMission(orgId, mission.mission_id)
      show(turnId, { status: 'refused' })
    } catch (error) {
      await refused(turnId, mission, error)
    }
  }, [orgId, refused, show])

  /** For exactly what was shown, once. `words`: those that leave instead of the ones of a search;
   * `kept`: the lines agreed to, of a list. */
  const answer = useCallback(
    async (
      sendingId: string,
      agreed: boolean,
      words: string | null = null,
      kept: number[] | null = null,
    ) => {
      const run = running.current
      if (run === null || run.missionId === null) return
      const say = (told: Pick<AskedSending, 'answer' | 'error'>) =>
        update(run.turnId, (turn) =>
          withAsked(turn, sendingId, (asked) => ({ ...asked, ...told })),
        )
      say({ answer: 'sending', error: null })
      try {
        await answerSending(orgId, run.missionId, { sending_id: sendingId, agreed, words, kept })
        say({ answer: agreed ? 'left' : 'kept', error: null })
      } catch (error) {
        const why = refusalOf(error, LOST)
        say(
          why.code === 'sending_not_pending'
            ? { answer: 'over', error: null }
            : { answer: 'waiting', error: why },
        )
      }
    },
    [orgId, update],
  )

  /** The route first, then the stream: as `useAnalysis`. */
  const stop = useCallback(async () => {
    const run = running.current
    if (run === null || run.stopping) return
    run.stopping = true
    if (run.missionId !== null) {
      update(run.turnId, (turn) =>
        turn.state.status === 'running'
          ? { ...turn, state: { ...turn.state, stopping: true } }
          : turn,
      )
      try {
        await stopMission(orgId, run.missionId)
      } catch {
        // Closing the stream, just below, ends the Mission too.
      }
      if (running.current !== run) return
    }
    running.current = null
    run.abort.abort()
    if (run.missionId === null) settle(run, false)
    show(run.turnId, {
      status: 'stopped',
      during: run.missionId === null ? 'preparation' : 'mission',
    })
  }, [orgId, settle, show, update])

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

  const isBusy = turns.some(
    ({ state }) =>
      state.status === 'resuming' ||
      state.status === 'preparing' ||
      state.status === 'running' ||
      (state.status === 'planned' && state.busy !== null),
  )

  return {
    turns,
    isBusy,
    model,
    forbidden,
    refusal: refusedRequest,
    send,
    approve,
    refuse,
    answer,
    stop,
    drop,
    reset,
  }
}

function newTurn(id: number, request: string, state: MissionState): MissionTurn {
  return { id, request, partialAccess: null, driveMayBeMissing: false, state }
}
