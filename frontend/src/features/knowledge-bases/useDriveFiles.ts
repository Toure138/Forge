import { useCallback, useEffect, useState } from 'react'
import { ApiError, type DriveFilePage, listDriveFiles } from '../../lib/api'

/** FR-61: at most 20 live checks in Drive for a page. */
const PAGE_SIZE = 20

export type DriveFilesState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; page: DriveFilePage }

/** The offsets of the pages up to the one shown, to go back; the server gives the next one. */
type Trail = readonly [number, ...number[]]

/**
 * The files of a mount that I can open in Drive now, page by page (FR-61). `version` changes with
 * the mount (a synchronization moved on): the page shown is then read again in place.
 */
export function useDriveFiles(orgId: string, kbId: string, mountId: string, version: string) {
  const [state, setState] = useState<DriveFilesState>({ status: 'loading' })
  const [trail, setTrail] = useState<Trail>([0])
  const offset = trail[trail.length - 1]

  useEffect(() => {
    let active = true
    listDriveFiles(orgId, kbId, mountId, { offset, limit: PAGE_SIZE })
      .then((page) => active && setState({ status: 'ready', page }))
      .catch((error: unknown) => {
        if (!active) return
        setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' })
      })
    return () => {
      active = false
    }
  }, [orgId, kbId, mountId, offset, version])

  const show = useCallback((next: Trail) => {
    setState({ status: 'loading' })
    setTrail(next)
  }, [])

  const nextOffset = state.status === 'ready' ? state.page.next_offset : null
  const [first, ...rest] = trail
  return {
    state,
    next: nextOffset === null ? null : () => show([...trail, nextOffset]),
    previous: rest.length === 0 ? null : () => show([first, ...rest.slice(0, -1)]),
  }
}
