import type { ReactNode } from 'react'
import { PageHeader } from '../layout/PageHeader'

const NO_SHARED_AGENT = "Aucun agent ne vous est partagé pour l'instant."

/**
 * The header and the conversation. With `sources`, the right part of a large screen (`--source`
 * of its width) is kept for the opened citation: `Citations` lays it there, over this frame;
 * meanwhile, it shows this text.
 */
export function ChatFrame({
  title,
  sources,
  children,
}: {
  title: ReactNode
  sources?: string
  children: ReactNode
}) {
  return (
    <div
      className={`relative isolate flex h-full flex-col [--source:0%] ${sources !== undefined ? 'split:[--source:51%]' : ''}`}
    >
      <PageHeader className="mr-(--source) pr-34 split:pr-36">
        <div className="min-w-0 text-xl leading-tight font-bold">{title}</div>
      </PageHeader>
      {children}
      {sources !== undefined && (
        <div className="absolute inset-y-0 right-0 hidden w-(--source) items-center justify-center border-l border-line bg-desk p-6 text-center text-muted split:flex">
          <p>{sources}</p>
        </div>
      )}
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
