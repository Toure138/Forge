import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type DriveNotice,
  type ModelRef,
  type PartialAccess,
  type RagFinal,
  type RagStep,
  type StreamEvent,
  type StreamOptions,
  streamAgent,
  streamConfiguredAgent,
} from '../../lib/api'
import { type Refusal, isSpendingRefusal, refusalOf } from './refusal'
import { isForbidden } from './useAgents'

/** Who a conversation is with: an agent of Forge, or an agent configured by someone (spec 009). */
export type AgentTarget = { kind: 'builtin'; name: string } | { kind: 'configured'; id: string }

/** The agent that answers from knowledge bases (spec 004): its own events and its own screen. */
export const RAG_AGENT = 'rag'

/**
 * The answer of the RAG agent (FR-50, AC-60). The streamed text is an unverified DRAFT, kept only
 * while the run streams; the verified answer of `final` always replaces it. A run that ends without
 * a valid `final` (error, malformed or missing event) keeps nothing of the draft.
 */
export type RagAnswer =
  | { status: 'streaming'; draft: string }
  /** `conversationId`: the conversation of the stored answer, to open its citations (FR-49). */
  | { status: 'verified'; final: RagFinal; conversationId: string }
  | { status: 'failed' }

/** Why an answer of the assistant ends before its end (spec 013, FR-12, FR-13). */
export type AnswerNotice = Extract<
  StreamEvent,
  { type: 'notice'; code: 'spending_limit_reached' | 'answer_truncated' }
>

export type ChatMessage =
  | { kind: 'user'; content: string }
  /** `notice` is told under the text, which stays. */
  | { kind: 'assistant'; content: string; tools: string[]; notice: AnswerNotice | null }
  | {
      kind: 'rag'
      /** The steps of the run, in the order received (FR-50). */
      steps: RagStep[]
      /** FR-47: some bases of the conversation are no longer readable. */
      partialAccess: PartialAccess | null
      /** Spec 006 (FR-43): the Drive documents are left out for me, whatever the question. */
      driveNotice: DriveNotice | null
      answer: RagAnswer
    }

type RagMessage = Extract<ChatMessage, { kind: 'rag' }>

/** Whether `target` answers from knowledge bases, with the events of the RAG agent. */
function answersFromBases(target: AgentTarget): boolean {
  // The only kind of a configured agent is `rag` (spec 009, Q1).
  return target.kind === 'configured' || target.name === RAG_AGENT
}

function stream(
  orgId: string,
  target: AgentTarget,
  text: string,
  options: StreamOptions,
  signal: AbortSignal,
): AsyncGenerator<StreamEvent> {
  return target.kind === 'configured'
    ? streamConfiguredAgent(orgId, target.id, text, options, signal)
    : streamAgent(orgId, target.name, text, options, signal)
}

/** What a new conversation starts with (sent with its first message only). */
export interface ConversationStart {
  modelId?: string
  /** The agent `rag` only: the bases of the conversation (FR-46). */
  knowledgeBaseIds?: readonly string[]
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** The RAG message after one event of its stream; the same message when the event changes nothing. */
function applyRagEvent(m: RagMessage, ev: StreamEvent, conversationId: string | undefined): RagMessage {
  switch (ev.type) {
    case 'step':
      return {
        ...m,
        steps: [...m.steps, ev.step],
        // Spec 008: a second answer is written from the start; `final` gives the one that is kept.
        answer:
          ev.step.name === 'rephrasing' && m.answer.status === 'streaming'
            ? { status: 'streaming', draft: '' }
            : m.answer,
      }
    case 'notice':
      if (ev.code === 'drive_excluded') return { ...m, driveNotice: ev.reason }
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
      }
      return { ...m, answer: { status: 'verified', final, conversationId } }
    }
    case 'error':
      return { ...m, answer: { status: 'failed' } }
    default:
      return m
  }
}

/** The draft is never kept: a run over without a verified answer has failed. */
function endRag(m: RagMessage): RagMessage {
  return m.answer.status === 'streaming' ? { ...m, answer: { status: 'failed' } } : m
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
 */
export function useChat(orgId: string, target: AgentTarget) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  /** Its code is translated by the component (lib/errors.ts). */
  const [error, setError] = useState<Refusal | null>(null)
  /** Refused with 403 `permission_denied` (e.g. demoted to Guest since the page was loaded). */
  const [forbidden, setForbidden] = useState(false)
  /** The conversation's model (FR-21); null until the server started the conversation. */
  const [model, setModel] = useState<ModelRef | null>(null)
  const threadId = useRef<string | undefined>(undefined)
  const controller = useRef<AbortController | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  const updateLast = (fn: (m: ChatMessage) => ChatMessage) =>
    setMessages((prev) => [...prev.slice(0, -1), fn(prev[prev.length - 1])])

  const updateRag = (fn: (m: RagMessage) => RagMessage) =>
    updateLast((m) => (m.kind === 'rag' ? fn(m) : m))

  const send = useCallback(
    async (text: string, start?: ConversationStart): Promise<boolean> => {
      const rag = answersFromBases(target)
      setError(null)
      setIsStreaming(true)
      setMessages((prev) => [
        ...prev,
        { kind: 'user', content: text },
        rag
          ? {
              kind: 'rag',
              steps: [],
              partialAccess: null,
              driveNotice: null,
              answer: { status: 'streaming', draft: '' },
            }
          : { kind: 'assistant', content: '', tools: [], notice: null },
      ])
      const abort = new AbortController()
      controller.current = abort
      // An existing conversation keeps its model and its bases: never ask for others (FR-18, FR-46).
      const options: StreamOptions =
        threadId.current === undefined
          ? { modelId: start?.modelId, knowledgeBaseIds: start?.knowledgeBaseIds }
          : { threadId: threadId.current }
      let verified = false
      let failed = false
      let refused = false
      try {
        for await (const ev of stream(orgId, target, text, options, abort.signal)) {
          if (ev.type === 'metadata') {
            threadId.current = ev.thread_id
            setModel(ev.model)
          } else if (ev.type === 'error') {
            // The agent's raw error text is never shown (FR-47): only its code.
            failed = true
            setError({ code: ev.code })
            if (rag) updateRag((m) => applyRagEvent(m, ev, threadId.current))
          } else if (rag) {
            if (ev.type === 'final' && !failed && threadId.current !== undefined) verified = true
            const conversationId = threadId.current
            updateRag((m) => applyRagEvent(m, ev, conversationId))
          } else if (ev.type === 'token') {
            updateLast((m) => (m.kind === 'assistant' ? { ...m, content: m.content + ev.text } : m))
          } else if (ev.type === 'tool' && ev.status === 'start') {
            updateLast((m) => (m.kind === 'assistant' ? { ...m, tools: [...m.tools, ev.name] } : m))
          } else if (
            ev.type === 'notice' &&
            (ev.code === 'spending_limit_reached' || ev.code === 'answer_truncated')
          ) {
            updateLast((m) => (m.kind === 'assistant' ? { ...m, notice: ev } : m))
          }
        }
        if (rag && !verified && !failed) setError({ code: 'agent_error' })
      } catch (e) {
        if (isAbort(e)) return true
        refused = isSpendingRefusal(e)
        if (refused) setMessages((prev) => prev.slice(0, -2))
        if (isForbidden(e)) setForbidden(true)
        else setError(refusalOf(e, 'unknown'))
      } finally {
        if (controller.current === abort) controller.current = null
        if (rag && !refused && !abort.signal.aborted) updateRag(endRag)
        setIsStreaming(false)
      }
      return !refused
    },
    [orgId, target],
  )

  const reset = () => {
    controller.current?.abort()
    threadId.current = undefined
    setMessages([])
    setError(null)
    setModel(null)
  }

  return { messages, isStreaming, error, forbidden, model, send, reset }
}
