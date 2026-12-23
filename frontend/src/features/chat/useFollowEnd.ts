import { type RefObject, useLayoutEffect, useRef } from 'react'
import type { ChatMessage } from './useChat'

/** How far from the end, in pixels, the reader still follows the conversation. */
const NEAR_END = 80

/**
 * Keeps the end of the conversation in sight: at each new question, then while the answer comes,
 * unless the reader has scrolled up to read something else.
 */
export function useFollowEnd(
  messages: readonly ChatMessage[],
  error: string | null,
): RefObject<HTMLDivElement | null> {
  const thread = useRef<HTMLDivElement>(null)
  const seen = useRef({ count: 0, end: 0 })

  useLayoutEffect(() => {
    const el = thread.current
    if (el === null) return
    const asked = messages.length > seen.current.count
    // The position is compared with the end as it was before this update.
    const following = seen.current.end - el.scrollTop - el.clientHeight < NEAR_END
    if (asked || (messages.length > 0 && following)) el.scrollTop = el.scrollHeight
    seen.current = { count: messages.length, end: el.scrollHeight }
  }, [messages, error])

  return thread
}
