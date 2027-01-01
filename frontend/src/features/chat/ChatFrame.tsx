import type { ReactNode } from 'react'
import { ActivityButton } from '../activity/ActivityButton'
import { PageHeader } from '../layout/PageHeader'

const NO_SHARED_AGENT = "Aucun assistant ne vous est partagé pour l'instant."

/**
 * The header and the conversation. While sources are open (`data-source`), the right part of a
 * large screen (`--source` of its width) is left to them: `Sources` lays them there, over this frame.
 * Without any, the conversation has the whole width.
 */
export function ChatFrame({
  title,
  actionRoom = 'pr-17 split:pr-40',
  children,
}: {
  title: ReactNode
  /** Kept free for the button of the conversation, at the right. */
  actionRoom?: string
  children: ReactNode
}) {
  return (
    <div className="relative isolate flex h-full flex-col [--source:0%] split:has-data-source:[--source:51%]">
      <PageHeader className={`mr-(--source) ${actionRoom}`}>
        <div className="min-w-0 text-xl leading-tight font-bold">
          {typeof title === 'string' ? <p className="line-clamp-2 wrap-anywhere">{title}</p> : title}
        </div>
        <ActivityButton />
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
