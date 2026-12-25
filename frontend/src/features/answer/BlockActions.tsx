import { type ReactNode, use } from 'react'
import { InProgress } from './inProgress'

/**
 * What can be done with a code or a table, once its answer is finished (FR-25). Until then, its
 * place stays empty, as high as a line of buttons: their arrival does not move the answer.
 */
export function BlockActions({ children }: { children: ReactNode }) {
  if (use(InProgress)) return <div className="h-11" />
  return <div className="flex flex-wrap items-center gap-2">{children}</div>
}
