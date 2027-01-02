import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type Document, type DocumentPage, deleteDocument, downloadOriginal, listDocuments } from '../../lib/api'
import { saveBlob } from '../chat/useCitationViewer'

/** FR-69, AC-83: statuses are read again this often while a document waits or is being read. */
export const REFRESH_INTERVAL_MS = 3_000

export type DocumentsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | {
      status: 'ready'
      page: DocumentPage
      /** Cursor of the page shown (`undefined`: the newest). */
      before: string | undefined
      /** Cursors of the newer pages, to go back. */
      newer: (string | undefined)[]
      /** Set when the last automatic refresh failed: the statuses shown may be old. */
      refreshError: string | null
    }

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/** The base itself is gone or no longer readable: nothing more to refresh. */
function isFinal(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404)
}

/** Whether some document of the base (any page) still waits or is being read. */
function inProgress(page: DocumentPage): boolean {
  return page.counts.pending + page.counts.processing > 0
}

/**
 * The documents of a base (`kb:read`), newest first, page by page (FR-28, FR-69). While a document
 * of the base is `pending` or `processing`, the page shown is read again every 3 s, then the
 * refresh stops (AC-83). A failed refresh keeps the last statuses and tries again 3 s later.
 * Each new `refreshToken` (an upload is over) reads the newest page again, where the new
 * documents are.
 */
export function useDocuments(orgId: string, kbId: string, refreshToken = 0) {
  const [state, setState] = useState<DocumentsState>({ status: 'loading' })
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  /** Shows the page at `before`, with `newer` as the way back. */
  const show = useCallback(
    async (before: string | undefined, newer: (string | undefined)[]) => {
      try {
        const page = await listDocuments(orgId, kbId, { before })
        if (mounted.current) {
          setState({ status: 'ready', page, before, newer, refreshError: null })
        }
      } catch (error) {
        if (mounted.current) setState({ status: 'error', code: codeOf(error) })
      }
    },
    [orgId, kbId],
  )

  useEffect(() => {
    let active = true
    listDocuments(orgId, kbId)
      .then(
        (page) =>
          active &&
          setState({ status: 'ready', page, before: undefined, newer: [], refreshError: null }),
      )
      .catch((error: unknown) => active && setState({ status: 'error', code: codeOf(error) }))
    return () => {
      active = false
    }
  }, [orgId, kbId, refreshToken])

  // Automatic refresh: one timer at a time, re-armed by each new state, none once all are done.
  useEffect(() => {
    if (state.status !== 'ready' || !inProgress(state.page)) return
    const { before } = state
    const timer = setTimeout(() => {
      listDocuments(orgId, kbId, { before })
        .then((page) => {
          if (!mounted.current) return
          setState((prev) =>
            prev.status === 'ready' && prev.before === before
              ? { ...prev, page, refreshError: null }
              : prev,
          )
        })
        .catch((error: unknown) => {
          if (!mounted.current) return
          setState((prev) => {
            if (prev.status !== 'ready' || prev.before !== before) return prev
            if (isFinal(error)) return { status: 'error', code: codeOf(error) }
            // A new object: the effect runs again and the next try comes 3 s later.
            return { ...prev, refreshError: codeOf(error) }
          })
        })
    }, REFRESH_INTERVAL_MS)
    return () => clearTimeout(timer)
  }, [state, orgId, kbId])

  const ready = state.status === 'ready' ? state : null

  const older = useCallback(() => {
    if (ready === null || ready.page.next_before === null) return
    void show(ready.page.next_before, [...ready.newer, ready.before])
  }, [ready, show])

  const newer = useCallback(() => {
    if (ready === null || ready.newer.length === 0) return
    void show(ready.newer[ready.newer.length - 1], ready.newer.slice(0, -1))
  }, [ready, show])

  /** Reads the page shown again (after an upload, a deletion). */
  const refresh = useCallback(async () => {
    if (ready === null) return show(undefined, [])
    return show(ready.before, ready.newer)
  }, [ready, show])

  /** FR-34: the caller asked for a confirmation. Reads the page again in any case. */
  const remove = useCallback(
    async (documentId: string): Promise<boolean> => {
      if (ready === null) return false
      const current = ready
      setBusy(true)
      setActionError(null)
      let ok = true
      try {
        await deleteDocument(orgId, kbId, documentId)
      } catch (error) {
        ok = false
        setActionError(codeOf(error))
      }
      // The last document of an older page gone: back to the newer one.
      const emptied = current.page.items.length === 1 && current.newer.length > 0
      await (emptied
        ? show(current.newer[current.newer.length - 1], current.newer.slice(0, -1))
        : show(current.before, current.newer))
      if (mounted.current) setBusy(false)
      return ok
    },
    [orgId, kbId, ready, show],
  )

  /** The file as it was given, saved on the computer of the person. */
  const download = useCallback(
    async ({ id, name }: Document) => {
      setActionError(null)
      try {
        saveBlob(await downloadOriginal(orgId, kbId, id), name)
      } catch (error) {
        if (mounted.current) setActionError(codeOf(error))
      }
    },
    [orgId, kbId],
  )

  return { state, busy, actionError, older, newer, refresh, remove, download }
}
