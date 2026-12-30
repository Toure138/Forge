import { useCallback, useMemo, useRef, useState } from 'react'

/**
 * A conversation of the server, and the numbers of its exchanges here. In a discussion with « Forge »
 * (spec 040), the answers of every kind share one: the server gives it one id, and each exchange
 * takes the next number, whatever answers it, so that they have one order.
 */
export interface Discussion {
  /** Null until the server created it. */
  id: string | null
  /** The same, at this very moment. */
  current: () => string | undefined
  /** At each message that the server accepts. */
  begin: (id: string) => void
  nextNumber: () => number
  /** The one that the next exchange will take. */
  comingNumber: () => number
  /** Another conversation: the numbers go on. */
  reset: () => void
}

export function useDiscussion(initial?: string): Discussion {
  const [id, setId] = useState<string | null>(initial ?? null)
  const now = useRef(initial)
  const last = useRef(0)
  const begin = useCallback((started: string) => {
    now.current = started
    setId(started)
  }, [])
  const current = useCallback(() => now.current, [])
  const nextNumber = useCallback(() => ++last.current, [])
  const comingNumber = useCallback(() => last.current + 1, [])
  const reset = useCallback(() => {
    now.current = undefined
    setId(null)
  }, [])
  return useMemo(
    () => ({ id, current, begin, nextNumber, comingNumber, reset }),
    [id, current, begin, nextNumber, comingNumber, reset],
  )
}
