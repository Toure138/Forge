import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type GivenBlock,
  type ConfirmationDecision,
  type ConfirmationEvent,
  type ExternalCallEvent,
  type ToolServerMetadata,
  decideToolConfirmation,
  type DriveNotice,
  type ModelRef,
  type PartialAccess,
  type CalculationFailed,
  type RagFinal,
  type StreamEvent,
  type StreamOptions,
  streamAgent,
  streamConfiguredAgent,
  streamTrial,
} from '../../lib/api'
import { type Refusal, isSpendingRefusal, refusalOf } from './refusal'
import { type Step, endSteps, withRagStep, withTool } from './steps'
import { isForbidden } from './useAgents'
import { type Discussion, useDiscussion } from './useDiscussion'

/**
 * Who a conversation is with: an agent of Forge, an agent configured by someone (spec 009), or the
 * draft of mine, for a trial (spec 015).
 */
export type AgentTarget =
  | { kind: 'builtin'; name: string }
  | { kind: 'configured'; id: string }
  | { kind: 'trial'; id: string }

/** The agent that answers from knowledge bases (spec 004): its own events and its own screen. */
export const RAG_AGENT = 'rag'
/** « Forge », in the list of the agents; the server calls so the discussions, not an agent. */
export const FORGE_AGENT = 'forge'

/**
 * The answer of the RAG agent (FR-50, AC-60). The streamed text is an unverified DRAFT, kept only
 * while the run streams; the verified answer of `final` always replaces it. A run that ends without
 * a valid `final` (error, malformed or missing event) keeps nothing of the draft, nor does a run
 * stopped by the person (spec 025, FR-29).
 */
export type RagAnswer =
  | { status: 'streaming'; draft: string }
  /** `conversationId`: the conversation of the stored answer, to open its citations (FR-49). */
  | { status: 'verified'; final: RagFinal; conversationId: string }
  | { status: 'failed' }
  | { status: 'stopped' }

/** Why an answer of the assistant ends before its end (spec 013, FR-12, FR-13). */
export type AnswerNotice = Extract<
  StreamEvent,
  { type: 'notice'; code: 'spending_limit_reached' | 'answer_truncated' }
>

/**
 * Spec 025: an answer of the assistant without its end, whose text stays: stopped by the person
 * (FR-28), or cut by a failure (FR-27).
 */
export type AnswerEnding = 'stopped' | 'cut'

/** `id`: the same for the whole life of the message on the screen. */
export type ChatMessage =
  | { kind: 'user'; id: number; content: string }
  /** `notice` and `ending` are told under the text, which stays. */
  | {
      kind: 'assistant'
      id: number
      content: string
      /** What can be drawn from its tables (spec 065). */
      blocks?: readonly GivenBlock[]
      /** The tools it used, in the order received. */
      steps: Step[]
      notice: AnswerNotice | null
      ending: AnswerEnding | null
      externalCalls?: ExternalCallEvent[]
      externalUnavailable?: 'not_connected' | 'other'
      stoppedAction?: boolean
      toolServer?: ToolServerMetadata | null
    }
  | {
      kind: 'rag'
      id: number
      /** The steps of the run, in the order received (FR-50). */
      steps: Step[]
      /** FR-47: some bases of the conversation are no longer readable. */
      partialAccess: PartialAccess | null
      /** Spec 006 (FR-43): the Drive documents are left out for me, whatever the question. */
      driveNotice: DriveNotice | null
      /** Spec 017 (FR-13): how many attached files were not read yet for this question. */
      filesNotReady?: number
      /** Spec 047 (FR-4): the files did not fit whole beside the question. */
      partlyRead?: { read: number; total: number }
      /** Spec 048 (FR-6): no exact calculation could be made. */
      calculationFailed?: CalculationFailed
      answer: RagAnswer
    }

/** An action may have reached an application: no button offers it a second time. */
export function mayHaveActed(message: ChatMessage | undefined): boolean {
  return (
    message?.kind === 'assistant' &&
    (message.externalCalls ?? []).some((call) => call.kind === 'action')
  )
}

type RagMessage = Extract<ChatMessage, { kind: 'rag' }>
type AssistantMessage = Extract<ChatMessage, { kind: 'assistant' }>

/** Whether `target` answers from knowledge bases, with the events of the RAG agent. */
function answersFromBases(target: AgentTarget): boolean {
  // The only kind of a configured agent is `rag` (spec 009, Q1).
  return target.kind !== 'builtin' || target.name === RAG_AGENT
}

function stream(
  orgId: string,
  target: AgentTarget,
  text: string,
  options: StreamOptions,
  signal: AbortSignal,
): AsyncGenerator<StreamEvent> {
  switch (target.kind) {
    case 'builtin':
      return streamAgent(orgId, target.name, text, options, signal)
    case 'configured':
      return streamConfiguredAgent(orgId, target.id, text, options, signal)
    case 'trial':
      return streamTrial(orgId, target.id, text, options, signal)
  }
}

/** What a new conversation starts with (sent with its first message only). */
export interface ConversationStart {
  modelId?: string
  toolServerId?: string
  /** The agent `rag` only: the bases of the conversation (FR-46). */
  knowledgeBaseIds?: readonly string[]
  /** Forge chose the model (spec 038). */
  automatic?: boolean
  /** The shared agent that this message goes to, in a discussion with « Forge » (spec 040). */
  target?: AgentTarget
  /** The card tried on this question (spec 049). */
  guideRevision?: string
}

/** What goes with a message; what a conversation starts with is read for its first one only. */
export interface SendOptions extends ConversationStart {
  /** « Répondre avec un tableau », for this question only (spec 027, FR-14). */
  asTable?: boolean
}

/** Not an answer of the server: the connection was lost. */
const LOST = 'network_error'

/** The RAG message after one event of its stream; the same message when the event changes nothing. */
function applyRagEvent(m: RagMessage, ev: StreamEvent, conversationId: string | undefined): RagMessage {
  switch (ev.type) {
    case 'step': {
      if (m.answer.status !== 'streaming') return m
      const { step } = ev
      // Spec 008: a second answer is written from the start; `final` gives the one that is kept.
      const again = step.name === 'rephrasing' && !('status' in step)
      return {
        ...m,
        steps: withRagStep(m.steps, step),
        answer: again ? { status: 'streaming', draft: '' } : m.answer,
      }
    }
    case 'notice':
      if (ev.code === 'drive_excluded') return { ...m, driveNotice: ev.reason }
      if (ev.code === 'attachments_not_ready') return { ...m, filesNotReady: ev.count }
      if (ev.code === 'attachments_partly_read') {
        return { ...m, partlyRead: { read: ev.read, total: ev.total } }
      }
      if (ev.code === 'calculation_failed') {
        return { ...m, calculationFailed: { cause: ev.cause, doubtful: ev.doubtful } }
      }
      return ev.code === 'partial_access'
        ? { ...m, partialAccess: { readable: ev.readable, total: ev.total } }
        : m
    case 'token':
      return m.answer.status === 'streaming'
        ? { ...m, answer: { status: 'streaming', draft: m.answer.draft + ev.text } }
        : m
    case 'final': {
      // Without a conversation (no valid `metadata`), its citations could not be opened: ignored.
      if (m.answer.status !== 'streaming' || conversationId === undefined) return m
      const final: RagFinal = {
        text: ev.text,
        outcome: ev.outcome,
        citations: ev.citations,
        message_id: ev.message_id,
        searched_question: ev.searched_question,
        truncated: ev.truncated,
        blocks: ev.blocks,
        ...(ev.elsewhere === undefined ? {} : { elsewhere: ev.elsewhere }),
        ...(ev.calculations === undefined ? {} : { calculations: ev.calculations }),
      }
      return {
        ...m,
        steps: endSteps(m.steps, 'done'),
        answer: { status: 'verified', final, conversationId },
      }
    }
    case 'error':
      return { ...m, steps: endSteps(m.steps, 'failed'), answer: { status: 'failed' } }
    default:
      return m
  }
}

/** The assistant's message after one event of its stream. */
function applyAssistantEvent(m: AssistantMessage, ev: StreamEvent): AssistantMessage {
  switch (ev.type) {
    case 'token':
      return { ...m, content: m.content + ev.text }
    case 'blocks':
      return { ...m, blocks: ev.blocks }
    case 'tool':
      return { ...m, steps: withTool(m.steps, ev) }
    case 'metadata':
      return ev.tool_server === undefined ? m : { ...m, toolServer: ev.tool_server }
    case 'external_call': {
      const calls = m.externalCalls ?? []
      return { ...m, externalCalls: calls.some((call) => call.call_id === ev.call_id)
        ? calls.map((call) => call.call_id === ev.call_id ? ev : call)
        : [...calls, ev] }
    }
    case 'notice':
      if (ev.code === 'external_tools_unavailable') return { ...m, externalUnavailable: ev.reason === 'not_connected' ? 'not_connected' : 'other' }
      return ev.code === 'spending_limit_reached' || ev.code === 'answer_truncated'
        ? { ...m, notice: ev }
        : m
    case 'error':
      return { ...m, steps: endSteps(m.steps, 'failed') }
    case 'done': {
      // A tool without its end: the limit stopped it, or the answer went on without it.
      const limited = m.notice?.code === 'spending_limit_reached'
      return { ...m, steps: endSteps(m.steps, limited ? 'failed' : 'skipped') }
    }
    default:
      return m
  }
}

function applyEvent(m: ChatMessage, ev: StreamEvent, conversationId: string | undefined): ChatMessage {
  if (m.kind === 'rag') return applyRagEvent(m, ev, conversationId)
  return m.kind === 'assistant' ? applyAssistantEvent(m, ev) : m
}

/**
 * What stays of an answer that ends before its end. A draft is never kept: a run over without a
 * verified answer has failed. A verified answer is whole.
 */
function endedBy(ending: AnswerEnding, m: ChatMessage): ChatMessage {
  if (m.kind === 'user') return m
  const status = ending === 'stopped' ? 'stopped' : 'failed'
  const steps = endSteps(m.steps, status)
  if (m.kind === 'rag') {
    return m.answer.status === 'streaming' ? { ...m, steps, answer: { status } } : m
  }
  // Cut before anything was shown: the error says it all.
  return ending === 'cut' && m.content === '' && steps.length === 0 ? m : { ...m, steps, ending }
}

/**
 * One conversation with `target` in the organization `orgId`. The conversation id (`thread_id`) and
 * its model are created by the server and taken from the `metadata` event; they are never invented
 * here. The model is fixed for the whole conversation (FR-18): `modelId` is sent with the first
 * message only, and `model` stays shown after a refusal (AC-26). Unmounting (another agent, another
 * organization) aborts the stream in progress.
 *
 * Spec 004: with the RAG agent, the bases are sent with the first message only (FR-46), and each
 * answer holds its steps, the partial access and the verified answer of `final` (FR-47, FR-50).
 * When the stream ends without a valid `final` and without an `error` event, the error is
 * `agent_error` (decided after T056): the unverified draft is never left on screen.
 *
 * Spec 013: `send` answers false when a spending limit refused the message. Nothing was created:
 * the exchange leaves the thread, and the caller keeps the question.
 *
 * Spec 025: `stop` ends the answer at once, and closes its request, which stops the model. The
 * server may have stored an answer at that very instant: its id is given again with each next
 * question, and this exchange is never used (FR-29).
 *
 * Spec 040: with a `discussion` with « Forge », each message has its own target and model.
 */
export function useChat(
  orgId: string,
  ofConversation: AgentTarget,
  initial?: { id: string; model: ModelRef },
  discussion?: Discussion,
) {
  const own = useDiscussion(initial?.id)
  const { id: conversationId, current, begin: startConversation, nextNumber, reset: forget } =
    discussion ?? own
  const inForge = discussion !== undefined
  const [messages, setMessages] = useState<ChatMessage[]>([])
  type Pending = { messageId: number; event: ConfirmationEvent; answerId?: string }
  const pendingRef = useRef<Pending | null>(null)
  const [confirmation, setConfirmation] = useState<Pending | null>(null)
  const setPending = useCallback((value: Pending | null) => {
    pendingRef.current = value
    setConfirmation(value)
  }, [])
  const [isStreaming, setIsStreaming] = useState(false)
  /** Its code is translated by the component (lib/errors.ts). */
  const [error, setError] = useState<Refusal | null>(null)
  /** Refused with 403 `permission_denied` (e.g. demoted to Guest since the page was loaded). */
  const [forbidden, setForbidden] = useState(false)
  /** The conversation's model (FR-21); null until the server started the conversation. */
  const [model, setModel] = useState<ModelRef | null>(initial?.model ?? null)
  const externalNoticeShown = useRef(false)
  /** The answer on its way. `answerId`: the one it will be stored with, once the server told it. */
  type Running = {
    messageId: number
    abort: AbortController
    answerId?: string
    verified: boolean
    actionMayBeSent?: boolean
    /** Puts on the screen the text received since the last image. */
    showText: () => void
  }
  const running = useRef<Running | null>(null)
  /** What `again` sends: the last message, with all that went with it. */
  const lastSent = useRef<{ text: string; options?: SendOptions } | null>(null)
  /** The answers stopped in this conversation, oldest first. */
  const stoppedIds = useRef<readonly string[]>([])

  useEffect(() => () => running.current?.abort.abort(), [])

  const update = useCallback(
    (id: number, fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((prev) => prev.map((m) => (m.id === id ? fn(m) : m))),
    [],
  )

  const runMessage = useCallback(
    async (text: string, { modelId, knowledgeBaseIds, asTable, toolServerId, automatic, guideRevision, target = ofConversation }: SendOptions = {},
      continuation?: { pending: Pending; decision: ConfirmationDecision }): Promise<boolean> => {
      if (running.current !== null) return false
      setPending(null)
      const rag = answersFromBases(target)
      const questionId = continuation ? undefined : nextNumber()
      const id = continuation?.pending.messageId ?? nextNumber()
      setError(null)
      setIsStreaming(true)
      if (questionId !== undefined) setMessages((prev) => [
        ...prev,
        { kind: 'user', id: questionId, content: text },
        rag
          ? {
              kind: 'rag',
              id,
              steps: [],
              partialAccess: null,
              driveNotice: null,
              answer: { status: 'streaming', draft: '' },
            }
          : { kind: 'assistant', id, content: '', steps: [], notice: null, ending: null },
      ])
      const abort = new AbortController()
      // At most one new text per image: more would only be work that nobody sees (plan, P9).
      let waiting: StreamEvent[] = []
      const showText = () => {
        if (waiting.length === 0) return
        const received = waiting
        waiting = []
        update(id, (m) => received.reduce((now, ev) => applyEvent(now, ev, current()), m))
      }
      const run: Running = {
        messageId: id,
        abort,
        verified: false,
        actionMayBeSent: continuation?.decision === 'approve',
        answerId: continuation?.pending.answerId,
        showText,
      }
      running.current = run
      // An existing conversation keeps its model and its bases: never ask for others (FR-18, FR-46).
      const threadId = current()
      const old: StreamOptions = { threadId, stoppedAnswerIds: stoppedIds.current, asTable }
      const options: StreamOptions = inForge
        ? { ...old, modelId, knowledgeBaseIds, automatic, guideRevision, forge: true }
        : threadId === undefined
          ? { modelId, knowledgeBaseIds, asTable, toolServerId, automatic }
          : old
      let failure: Refusal | null = null
      let done = false
      try {
        const source = continuation
          ? decideToolConfirmation(orgId, continuation.pending.event.confirmation_id, continuation.decision, abort.signal)
          : stream(orgId, target, text, options, abort.signal)
        for await (const ev of source) {
          // Received with what came before the stop, but not shown yet: too late.
          if (abort.signal.aborted) return true
          if (ev.type === 'token') {
            // A hidden tab has no image: the text waits for the next event of another kind.
            if (waiting.push(ev) === 1) {
              requestAnimationFrame(() => {
                if (!abort.signal.aborted) showText()
              })
            }
            continue
          }
          showText()
          if (ev.type === 'notice' && ev.code === 'external_tools_unavailable') {
            if (externalNoticeShown.current) continue
            externalNoticeShown.current = true
          }
          if (ev.type === 'metadata') {
            startConversation(ev.thread_id)
            run.answerId = ev.answer_id ?? run.answerId
            setModel(ev.model)
          } else if (ev.type === 'confirmation') {
            setPending({ messageId: id, event: ev, answerId: run.answerId })
          } else if (ev.type === 'error') {
            // The agent's raw error text is never shown (FR-47): only its code.
            failure = { code: ev.code }
          } else if (ev.type === 'done') {
            done = true
          }
          const conversation = current()
          if (ev.type === 'final' && failure === null && conversation !== undefined) {
            run.verified = true
          }
          update(id, (m) => applyEvent(m, ev, conversation))
        }
        if (abort.signal.aborted) return true
        if (rag && !run.verified) failure ??= { code: 'agent_error' }
        // The connection may be cut without an error of the browser.
        if (!rag && !done && pendingRef.current === null) failure ??= { code: LOST }
      } catch (e) {
        if (abort.signal.aborted) return true
        if (questionId !== undefined && isSpendingRefusal(e)) {
          setMessages((prev) => prev.filter((m) => m.id !== id && m.id !== questionId))
          setError(refusalOf(e, LOST))
          return false
        }
        if (isForbidden(e)) setForbidden(true)
        failure = refusalOf(e, LOST)
      } finally {
        if (!abort.signal.aborted) showText()
        // Stopped, or replaced by another one: no longer its place to say.
        if (running.current === run) {
          running.current = null
          setIsStreaming(false)
        }
      }
      if (failure !== null) {
        setPending(null)
        setError(failure)
        update(id, (m) => endedBy('cut', m))
      }
      return true
    },
    [orgId, ofConversation, inForge, current, startConversation, nextNumber, update, setPending],
  )

  const send = useCallback((text: string, options?: SendOptions) => {
    lastSent.current = { text, options }
    return runMessage(text, options)
  }, [runMessage])

  /** Takes the last exchange, which failed, off the screen (spec 058, FR-4). */
  const dropLast = useCallback(() => {
    if (running.current !== null) return
    setError(null)
    setMessages((prev) => prev.slice(0, Math.max(0, prev.findLastIndex((m) => m.kind === 'user'))))
  }, [])

  /** The same message, in the place of the one that failed. */
  const again = useCallback(async (): Promise<boolean> => {
    const last = lastSent.current
    if (last === null || running.current !== null) return true
    dropLast()
    return runMessage(last.text, last.options)
  }, [dropLast, runMessage])

  const decide = useCallback((decision: ConfirmationDecision) => {
    const pending = pendingRef.current
    if (pending === null || running.current !== null) return
    void runMessage('', {}, { pending, decision })
  }, [runMessage])

  /** Ends the answer in progress, without waiting for the server (FR-28). */
  const stop = useCallback(() => {
    const run = running.current
    if (run === null) return
    running.current = null
    setPending(null)
    run.showText()
    run.abort.abort()
    setIsStreaming(false)
    if (run.verified) return // already whole: read, so it stays in the memory of the conversation
    if (run.answerId !== undefined) stoppedIds.current = [...stoppedIds.current, run.answerId]
    update(run.messageId, (m) => {
      const ended = endedBy('stopped', m)
      return ended.kind === 'assistant' && run.actionMayBeSent
        ? { ...ended, stoppedAction: true } : ended
    })
  }, [update, setPending])

  /** The conversation that a first attached file created (spec 017, FR-3): no message yet. */
  const begin = useCallback((created: { id: string; model: ModelRef }) => {
    startConversation(created.id)
    setModel(created.model)
    setError(null)
  }, [startConversation])

  const reset = () => {
    running.current?.abort.abort()
    running.current = null
    setPending(null)
    forget()
    stoppedIds.current = []
    externalNoticeShown.current = false
    setIsStreaming(false)
    setMessages([])
    setError(null)
    setModel(null)
  }

  return {
    messages,
    isStreaming,
    error,
    forbidden,
    model,
    conversationId,
    begin,
    send,
    again,
    dropLast,
    stop,
    reset,
    confirmation,
    decide,
  }
}
