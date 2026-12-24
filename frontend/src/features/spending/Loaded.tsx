import type { ReactNode } from 'react'
import { messageFor } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import type { Loadable } from './useSpending'

/** What was read, or that it is being read, or why it could not be. */
export function Loaded<T>({
  state,
  onRetry,
  children,
}: {
  state: Loadable<T>
  onRetry: () => void
  children: (value: T) => ReactNode
}) {
  if (state.status === 'ready') return children(state.value)
  if (state.status === 'loading') {
    return (
      <p role="status" className="mt-3 text-muted">
        Chargement…
      </p>
    )
  }
  return (
    <div className="mt-3 space-y-3">
      <p role="alert" className="text-danger">
        {messageFor(state.code)}
      </p>
      <button type="button" onClick={onRetry} className={BUTTON}>
        Réessayer
      </button>
    </div>
  )
}
