import type { ReactNode } from 'react'
import type { PartialAccess } from '../../lib/api'
import { DRIVE_MAY_BE_MISSING, partialAccessMessage } from '../../lib/errors'
import { useArrival } from './useArrival'

/** What the turns of the Analyst and of the Missions have in common (specs 012 and 033). */

/** Fixed sentences: they say nothing of a document left out (FR-17). */
export function Notices({
  partialAccess,
  driveMayBeMissing,
}: {
  partialAccess: PartialAccess | null
  driveMayBeMissing: boolean
}) {
  if (partialAccess === null && !driveMayBeMissing) return null
  return (
    <div role="status" className="space-y-1 text-sm text-pretty text-warn">
      {partialAccess !== null && <p>{partialAccessMessage(partialAccess)}</p>}
      {driveMayBeMissing && <p>{DRIVE_MAY_BE_MISSING}</p>}
    </div>
  )
}

/** How a request ended without a result. It takes the focus: the button pressed is gone. */
export function Ending({ failed = false, children }: { failed?: boolean; children: ReactNode }) {
  const text = useArrival<HTMLParagraphElement>()
  return (
    <p
      ref={text}
      tabIndex={-1}
      role={failed ? 'alert' : undefined}
      className={`scroll-my-6 outline-none text-pretty ${failed ? 'text-danger' : ''}`}
    >
      {children}
    </p>
  )
}
