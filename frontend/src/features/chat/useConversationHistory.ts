import { useCallback, useEffect, useRef, useState } from 'react'
import { readConversation, readOlderExchanges, type ConversationView } from '../../lib/api'

export function useConversationHistory(orgId: string, conversationId: string) {
  const [view, setView] = useState<ConversationView | null>(null)
  const [loading, setLoading] = useState(true)
  const [olderLoading, setOlderLoading] = useState(false)
  const [error, setError] = useState(false)
  const [olderError, setOlderError] = useState(false)
  const generation = useRef(0)

  const reload = useCallback(async () => {
    const request = ++generation.current
    setLoading(true)
    setView(null)
    setOlderLoading(false)
    setError(false)
    setOlderError(false)
    try {
      const result = await readConversation(orgId, conversationId)
      if (request === generation.current) setView(result)
    } catch {
      if (request === generation.current) { setView(null); setError(true) }
    } finally {
      if (request === generation.current) setLoading(false)
    }
  }, [orgId, conversationId])

  const invalidate = useCallback(() => { generation.current++ }, [])
  useEffect(() => {
    let active = true
    queueMicrotask(() => { if (active) void reload() })
    return () => { active = false; invalidate() }
  }, [reload, invalidate])

  const older = useCallback(async () => {
    if (!view?.has_older || olderLoading || view.exchanges.length === 0) return
    const request = generation.current
    setOlderLoading(true)
    setOlderError(false)
    try {
      const page = await readOlderExchanges(orgId, conversationId, view.exchanges[0].position)
      if (request === generation.current) {
        setView((previous) => previous ? {
          ...previous, exchanges: [...page.exchanges, ...previous.exchanges], has_older: page.has_older,
        } : previous)
      }
    } catch {
      if (request === generation.current) setOlderError(true)
    } finally {
      if (request === generation.current) setOlderLoading(false)
    }
  }, [orgId, conversationId, view, olderLoading])

  return { view, loading, olderLoading, error, olderError, reload, older }
}
