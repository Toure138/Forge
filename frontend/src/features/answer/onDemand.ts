import { useEffect, useSyncExternalStore } from 'react'

/**
 * A hook that loads a part of the code the first time a component needs it, then gives it at once
 * to all: `undefined` until then. An answer without code nor formula loads nothing (AC-21). If the
 * loading fails, nothing is said: the text stays as it is, and the next component that needs it
 * tries again.
 */
export function onDemand<Part>(load: () => Promise<Part>): (needed: boolean) => Part | undefined {
  let part: Part | undefined
  let loading = false
  const listeners = new Set<() => void>()

  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
    }
  }

  const start = async () => {
    if (part !== undefined || loading) return
    loading = true
    try {
      part = await load()
      for (const listener of listeners) listener()
    } catch {
      // Left without it.
    } finally {
      loading = false
    }
  }

  return function useOnDemand(needed) {
    useEffect(() => {
      if (needed) void start()
    }, [needed])
    return useSyncExternalStore(subscribe, () => (needed ? part : undefined))
  }
}
