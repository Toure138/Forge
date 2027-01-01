import { useCallback, useRef, useState } from 'react'
import { useIsWide } from '../chat/useIsWide'

const KEY = 'forge.activity'

function remembered(): boolean {
  try {
    return localStorage.getItem(KEY) === 'open'
  } catch {
    return false
  }
}

function remember(open: boolean): void {
  try {
    localStorage.setItem(KEY, open ? 'open' : 'closed')
  } catch {
    // Storage unavailable (private mode): the choice is simply not remembered.
  }
}

/**
 * Whether the panel is open (spec 064, FR-6): beside the discussion on a large screen, as it was
 * left on this device; over it on a phone, closed at first. Closing it gives the focus back to its
 * button.
 */
export function useActivityPanel() {
  const isWide = useIsWide()
  const [beside, setBeside] = useState(remembered)
  const [over, setOver] = useState(false)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const open = isWide ? beside : over

  const set = useCallback(
    (wanted: boolean) => {
      if (isWide) {
        setBeside(wanted)
        remember(wanted)
      } else setOver(wanted)
    },
    [isWide],
  )
  const close = useCallback(() => {
    set(false)
    // Once what covers it is gone.
    requestAnimationFrame(() => buttonRef.current?.focus())
  }, [set])
  /** To go where a line leads: what is over the screen leaves it. */
  const leave = useCallback(() => setOver(false), [])

  return { open, isWide, toggle: () => set(!open), close, leave, buttonRef }
}
