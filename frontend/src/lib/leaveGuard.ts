import { createContext, useCallback, useContext, useEffect, useState } from 'react'

/** Tells the enclosing scopes that one more (+1) or one less (-1) piece of work is in progress. */
type Report = (delta: 1 | -1) => void

const LeaveGuardContext = createContext<Report | null>(null)

/**
 * Makes the work reported inside `children` known to the scope that renders it (and to the
 * scopes above it): `value` is the `report` of `useLeaveGuardScope`.
 */
export const LeaveGuardProvider = LeaveGuardContext.Provider

/**
 * Declares work that leaving would lose (T083: transfers of an upload) while `active`: closing or
 * reloading the browser tab asks the browser for its native warning (`beforeunload`), and every
 * enclosing scope (`useLeaveGuardScope`) knows something is in progress, to confirm a navigation
 * inside the application. Both are removed as soon as `active` is false, or on unmount.
 */
export function useLeaveGuard(active: boolean): void {
  const report = useContext(LeaveGuardContext)
  useEffect(() => {
    if (!active) return
    report?.(1)
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      // Older browsers show their warning only when `returnValue` is set (any text is ignored).
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      report?.(-1)
    }
  }, [active, report])
}

/**
 * A part of the screen that unmounts what it renders (a base's screen, a tab of the application):
 * `blocked` while some work declared by `useLeaveGuard` below it is in progress. Its `report` is
 * given to a `LeaveGuardProvider` around its children; it also tells the enclosing scope.
 */
export function useLeaveGuardScope(): { blocked: boolean; report: Report } {
  const parent = useContext(LeaveGuardContext)
  const [count, setCount] = useState(0)
  const report = useCallback<Report>(
    (delta) => {
      setCount((current) => current + delta)
      parent?.(delta)
    },
    [parent],
  )
  return { blocked: count > 0, report }
}
