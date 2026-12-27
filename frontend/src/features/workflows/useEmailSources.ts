import { useRef, useState } from 'react'
import { type EmailSourceView, openEmailSource } from '../../lib/api'

export function useEmailSources(orgId: string, runId: string) {
  const [opened, setOpened] = useState<{ n: number; view: EmailSourceView | null } | null>(null)
  const request = useRef(0)
  const origin = useRef<HTMLElement | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const open = async (n: number, marker: HTMLElement) => {
    const mine = ++request.current
    origin.current = marker
    setOpened({ n, view: null })
    const view = await openEmailSource(orgId, runId, n).catch((): EmailSourceView => ({ status: 'unavailable', source: null }))
    if (mine !== request.current) return
    setOpened({ n, view })
    requestAnimationFrame(() => panel.current?.focus())
  }
  const close = () => {
    request.current += 1
    setOpened(null)
    origin.current?.focus()
  }
  return { opened, panel, open, close }
}
