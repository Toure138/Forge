import { useCallback, useEffect, useRef, useState } from 'react'
import { type HistoryPage, listHistory } from '../../lib/api'

export function useHistory(orgId: string) {
  const [page, setPage] = useState<HistoryPage | null>(null)
  const [words, setWords] = useState('')
  const [loading, setLoading] = useState(true)
  const [moreLoading, setMoreLoading] = useState(false)
  const [error, setError] = useState(false)
  const active = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    void listHistory(orgId, '', null, controller.signal).then(
      (result) => { if (!controller.signal.aborted) { setPage(result); setLoading(false) } },
      () => { if (!controller.signal.aborted) { setError(true); setLoading(false) } },
    )
    return () => controller.abort()
  }, [orgId])

  const search = useCallback(async (query: string) => {
    active.current?.abort()
    const controller = new AbortController()
    active.current = controller
    setWords(query)
    setPage(null)
    setMoreLoading(false)
    setLoading(true)
    setError(false)
    try {
      const result = await listHistory(orgId, query, null, controller.signal)
      if (!controller.signal.aborted) setPage(result)
    } catch {
      if (!controller.signal.aborted) setError(true)
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [orgId])

  const more = useCallback(async () => {
    if (!page?.next || moreLoading || loading) return
    const controller = new AbortController()
    active.current = controller
    setMoreLoading(true)
    setError(false)
    try {
      const next = await listHistory(orgId, words, page.next, controller.signal)
      if (!controller.signal.aborted) setPage({ ...next, entries: [...page.entries, ...next.entries] })
    } catch {
      if (!controller.signal.aborted) setError(true)
    } finally {
      if (!controller.signal.aborted) setMoreLoading(false)
    }
  }, [orgId, words, page, moreLoading, loading])

  return { page, words, loading, moreLoading, error, search, more }
}
