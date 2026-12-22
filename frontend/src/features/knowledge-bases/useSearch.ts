import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type DriveNotice, type SearchHit, searchKnowledgeBases } from '../../lib/api'

export type SearchState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /** `driveNotice` (spec 006, FR-43): the Drive documents are left out, whatever the query. */
  | { status: 'ready'; hits: SearchHit[]; driveNotice: DriveNotice | null }

/**
 * Direct search (FR-40): passages of the given bases, nearest first, without any agent nor
 * conversation model. A new search abandons the one still running, and leaving the screen
 * abandons it too; the answer of an abandoned search is never shown.
 */
export function useSearch(orgId: string) {
  const [state, setState] = useState<SearchState>({ status: 'idle' })
  const current = useRef<AbortController | null>(null)

  useEffect(
    () => () => {
      current.current?.abort()
      current.current = null
    },
    [],
  )

  /** `query` is already trimmed and not empty (the server refuses an empty one). */
  const search = useCallback(
    async (query: string, knowledgeBaseIds: string[]) => {
      current.current?.abort()
      const controller = new AbortController()
      current.current = controller
      setState({ status: 'loading' })
      try {
        const { hits, drive_notice: driveNotice } = await searchKnowledgeBases(
          orgId,
          { query, knowledge_base_ids: knowledgeBaseIds },
          controller.signal,
        )
        if (current.current === controller) {
          setState({ status: 'ready', hits, driveNotice })
        }
      } catch (error) {
        if (current.current !== controller || controller.signal.aborted) return
        setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' })
      } finally {
        if (current.current === controller) current.current = null
      }
    },
    [orgId],
  )

  return { state, search }
}
