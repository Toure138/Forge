import { type RefObject, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

/** How far from the end, in pixels, a reader who comes back follows the conversation again. */
const NEAR_END = 80

export interface FollowEnd {
  /** The part that scrolls. */
  thread: RefObject<HTMLDivElement | null>
  /** The reader has scrolled up: the end is no longer followed. */
  away: boolean
  /** Shows the end, and follows it again. */
  toEnd: () => void
}

/**
 * Keeps the end of the conversation in sight: at each new question, then while the answer comes.
 * As soon as the reader scrolls up, even a little, nothing moves any more (spec 025, FR-26), until
 * the end is in sight again: by hand, by `toEnd`, or because the text is shorter or its place larger.
 */
export function useFollowEnd(messages: readonly unknown[], error: unknown): FollowEnd {
  const thread = useRef<HTMLDivElement>(null)
  const [away, setAway] = useState(false)
  /** `top`, `end`: the position and the height when they were last looked at. */
  const seen = useRef({ count: 0, top: 0, end: 0, following: true })

  const follow = (following: boolean) => {
    seen.current.following = following
    setAway(!following)
  }

  /** Did the reader move, in a conversation that ends at `end`? */
  const look = useCallback((el: HTMLElement, end: number) => {
    const left = end - el.scrollTop - el.clientHeight
    // Nothing below. A shorter text may have moved it, not the reader.
    if (el.scrollHeight - el.scrollTop - el.clientHeight <= 1) follow(true)
    else if (el.scrollTop < seen.current.top && left > 1) follow(false)
    else if (el.scrollTop > seen.current.top && left < NEAR_END) follow(true)
    seen.current.top = el.scrollTop
  }, [])

  const toEnd = useCallback(() => {
    const el = thread.current
    if (el === null) return
    el.scrollTop = el.scrollHeight
    seen.current.top = el.scrollTop
    follow(true)
  }, [])

  useEffect(() => {
    const el = thread.current
    if (el === null) return
    const onScroll = () => look(el, el.scrollHeight)
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [look])

  // The window, or a code that is reduced: neither a scroll nor a message tells it.
  useEffect(() => {
    const el = thread.current
    if (el === null || typeof ResizeObserver === 'undefined') return
    const sizes = new ResizeObserver(() => look(el, el.scrollHeight))
    for (const watched of [el, ...el.children]) sizes.observe(watched)
    return () => sizes.disconnect()
  }, [look])

  useLayoutEffect(() => {
    const el = thread.current
    if (el === null) return
    // The browser tells a scroll later: the text may arrive before.
    look(el, seen.current.end)
    const asked = messages.length > seen.current.count
    if (messages.length > 0 && (asked || seen.current.following)) toEnd()
    seen.current.count = messages.length
    seen.current.end = el.scrollHeight
  }, [messages, error, look, toEnd])

  // A new conversation has no end to go back to; its first question is followed.
  return { thread, away: away && messages.length > 0, toEnd }
}
