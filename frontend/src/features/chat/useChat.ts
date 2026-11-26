import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type ModelRef, streamAgent } from '../../lib/api'
import { isForbidden } from './useAgents'

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  tools?: string[]
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/**
 * One conversation with `agent` in the organization `orgId`. The conversation id (`thread_id`) and
 * its model are created by the server and taken from the `metadata` event; they are never invented
 * here. The model is fixed for the whole conversation (FR-18): `modelId` is sent with the first
 * message only, and `model` stays shown after a refusal (AC-26). Unmounting (another agent, another
 * organization) aborts the stream in progress.
 */
export function useChat(orgId: string, agent: string) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  /** Error code, translated by the component (lib/errors.ts). */
  const [error, setError] = useState<string | null>(null)
  /** Refused with 403 `permission_denied` (e.g. demoted to Guest since the page was loaded). */
  const [forbidden, setForbidden] = useState(false)
  /** The conversation's model (FR-21); null until the server started the conversation. */
  const [model, setModel] = useState<ModelRef | null>(null)
  const threadId = useRef<string | undefined>(undefined)
  const controller = useRef<AbortController | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  const updateLast = (fn: (m: ChatMessage) => ChatMessage) =>
    setMessages((prev) => [...prev.slice(0, -1), fn(prev[prev.length - 1])])

  const send = useCallback(
    async (text: string, modelId?: string) => {
      setError(null)
      setIsStreaming(true)
      setMessages((prev) => [
        ...prev,
        { role: 'user', content: text },
        { role: 'assistant', content: '', tools: [] },
      ])
      const abort = new AbortController()
      controller.current = abort
      // An existing conversation keeps its model: never ask for another one (FR-18).
      const options =
        threadId.current === undefined ? { modelId } : { threadId: threadId.current }
      try {
        for await (const ev of streamAgent(orgId, agent, text, options, abort.signal)) {
          if (ev.type === 'metadata') {
            threadId.current = ev.thread_id
            setModel(ev.model)
          } else if (ev.type === 'token') updateLast((m) => ({ ...m, content: m.content + ev.text }))
          else if (ev.type === 'tool' && ev.status === 'start')
            updateLast((m) => ({ ...m, tools: [...(m.tools ?? []), ev.name] }))
          // The agent's raw error text is never shown (FR-47): only its code.
          else if (ev.type === 'error') setError(ev.code)
        }
      } catch (e) {
        if (isAbort(e)) return
        if (isForbidden(e)) setForbidden(true)
        else setError(e instanceof ApiError ? e.code : 'unknown')
      } finally {
        if (controller.current === abort) controller.current = null
        setIsStreaming(false)
      }
    },
    [orgId, agent],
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
