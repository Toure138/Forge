import { useRef, useState } from 'react'
import { type WorkflowFinal, openEmailSource, openEventSource } from '../../lib/api'
import { eventWhen } from '../../lib/personalSources'

/** An email or an event that a result cites, in words. Untrusted: plain text only. */
export interface PersonalItem {
  title: string
  /** Who sent it and when, or when it is. */
  detail: string
}

type Opened = PersonalItem & { text: string }

const emailItem = (email: { subject: string; sender: string; date: string }): PersonalItem => ({
  title: email.subject || '(sans objet)',
  detail: `${email.sender}, ${new Date(email.date).toLocaleString('fr-FR')}`,
})

export function personalSourcesOf(final: WorkflowFinal): (PersonalItem & { n: number })[] {
  return final.source === 'calendar'
    ? final.event_sources.map((event) => ({ n: event.n, title: event.title, detail: eventWhen(event) }))
    : final.email_sources.map((email) => ({ n: email.n, ...emailItem(email) }))
}

/** The passage of a source, read again at Google with my authorization; null: no longer there. */
async function read(
  source: WorkflowFinal['source'],
  orgId: string,
  runId: string,
  n: number,
): Promise<Opened | null> {
  try {
    if (source === 'calendar') {
      const { source: event } = await openEventSource(orgId, runId, n)
      return event && { title: event.title, detail: eventWhen(event), text: event.text }
    }
    const { source: email } = await openEmailSource(orgId, runId, n)
    return email && { ...emailItem(email), text: email.text }
  } catch {
    return null
  }
}

export function usePersonalSources(source: WorkflowFinal['source'], orgId: string, runId: string) {
  /** `item`: undefined until Google answered. */
  const [opened, setOpened] = useState<{ n: number; item?: Opened | null } | null>(null)
  const request = useRef(0)
  const origin = useRef<HTMLElement | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const open = async (n: number, marker: HTMLElement) => {
    const mine = ++request.current
    origin.current = marker
    setOpened({ n })
    const item = await read(source, orgId, runId, n)
    if (mine !== request.current) return
    setOpened({ n, item })
    requestAnimationFrame(() => panel.current?.focus())
  }
  const close = () => {
    request.current += 1
    setOpened(null)
    origin.current?.focus()
  }
  return { opened, panel, open, close }
}
