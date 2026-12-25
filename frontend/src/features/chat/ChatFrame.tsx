import type { ReactNode } from 'react'
import { PageHeader } from '../layout/PageHeader'

const NO_SHARED_AGENT = "Aucun agent ne vous est partagé pour l'instant."

/**
 * The header and the conversation. While a citation is open (`data-source`), the right part of a
 * large screen (`--source` of its width) is left to it: `Citations` lays it there, over this frame.
 * Without any, the conversation has the whole width.
 */
export function ChatFrame({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <div className="relative isolate flex h-full flex-col [--source:0%] split:has-data-source:[--source:51%]">
      <PageHeader className="mr-(--source) pr-34 split:pr-36">
        <div className="min-w-0 text-xl leading-tight font-bold">{title}</div>
      </PageHeader>
      {children}
    </div>
  )
}

/** What the chat says instead of a conversation. */
export function Notice({ children }: { children: ReactNode }) {
  return <div className="mx-auto w-full max-w-180 px-4 py-6 split:px-7">{children}</div>
}

export function NoSharedAgent() {
  return (
    <Notice>
      <p className="text-muted">{NO_SHARED_AGENT}</p>
    </Notice>
  )
}
