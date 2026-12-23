import { type RefObject, useEffect, useRef, useState } from 'react'

/**
 * Gives the focus to an element when it appears: it takes the place of what had the focus. It is
 * shown under the request it answers (`data-turn`), as far as a long request lets it. The element
 * needs `tabIndex={-1}`; it is not a control, so it shows no outline. Nothing with `active` false.
 */
export function useArrival<T extends HTMLElement>(active = true): RefObject<T | null> {
  const ref = useRef<T>(null)
  const [arrives] = useState(active)
  useEffect(() => {
    if (!arrives) return
    const element = ref.current
    element?.focus({ preventScroll: true })
    // `scrollIntoView` is absent from jsdom.
    element?.closest('[data-turn]')?.scrollIntoView?.({ block: 'start' })
    element?.scrollIntoView?.({ block: 'nearest' })
  }, [arrives])
  return ref
}
