import { type ReactNode, use } from 'react'
import { InProgress } from './inProgress'

/** What can be done with a code or a table, once its answer is finished (FR-25). */
export function BlockActions({ children }: { children: ReactNode }) {
  return use(InProgress) ? null : (
    <div className="flex flex-wrap items-center gap-2">{children}</div>
  )
}
