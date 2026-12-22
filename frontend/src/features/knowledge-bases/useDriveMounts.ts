import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type DriveId,
  type DriveMountList,
  createDriveMount,
  deleteDriveMount,
  listDriveMounts,
  syncDriveMount,
  takeOverDriveMount,
} from '../../lib/api'
import { REFRESH_INTERVAL_MS } from './useDocuments'

export type DriveMountsState =
  | { status: 'loading' }
  | { status: 'error'; error: unknown }
  | {
      status: 'ready'
      list: DriveMountList
      /** The last automatic refresh failed: what is shown may be old. */
      stale: boolean
    }

/** What an action just did: said by the component. */
export type DriveMountNotice =
  | 'sync_requested'
  | 'sync_already_pending'
  | 'taken_over'
  | 'mounted'
  | 'unmounted'

export type MountResult = { ok: true } | { ok: false; error: unknown }

/** The base itself is gone or no longer readable: nothing more to refresh. */
function isFinal(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404)
}

/** Whether a mount is being synchronized, or has documents still waiting to be read. */
function inProgress({ mounts }: DriveMountList): boolean {
  return mounts.some((m) => m.status === 'syncing' || m.counts.pending > 0)
}

/**
 * The Drive folders mounted on a base (`kb:read`) and their actions (`kb:write`). While one is in
 * progress, the list is read again every 3 s (one timer, re-armed by each new state), then the
 * refresh stops; a failed refresh keeps what is shown and tries again 3 s later. The list is read
 * again after every action, refused ones included (the mount may have changed meanwhile).
 */
export function useDriveMounts(orgId: string, kbId: string) {
  const [state, setState] = useState<DriveMountsState>({ status: 'loading' })
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<unknown>(null)
  const [notice, setNotice] = useState<DriveMountNotice | null>(null)
  const mounted = useRef(true)

  const read = useCallback(
    (onError: (error: unknown) => void) =>
      listDriveMounts(orgId, kbId)
        .then((list) => {
          if (mounted.current) setState({ status: 'ready', list, stale: false })
        })
        .catch((error: unknown) => {
          if (mounted.current) onError(error)
        }),
    [orgId, kbId],
  )

  useEffect(() => {
    mounted.current = true
    void read((error) => setState({ status: 'error', error }))
    return () => {
      mounted.current = false
    }
  }, [read])

  const refresh = useCallback(
    () =>
      read((error) =>
        // A new object each time: the effect below runs again, so the next try comes 3 s later.
        setState((prev) =>
          prev.status === 'ready' && !isFinal(error)
            ? { ...prev, stale: true }
            : { status: 'error', error },
        ),
      ),
    [read],
  )

  useEffect(() => {
    if (state.status !== 'ready' || !inProgress(state.list)) return
    const timer = setTimeout(() => void refresh(), REFRESH_INTERVAL_MS)
    return () => clearTimeout(timer)
  }, [state, refresh])

  const run = useCallback(
    async (action: () => Promise<DriveMountNotice>): Promise<void> => {
      setBusy(true)
      setActionError(null)
      setNotice(null)
      try {
        const done = await action()
        if (mounted.current) setNotice(done)
      } catch (error) {
        if (mounted.current) setActionError(error)
      }
      await refresh()
      if (mounted.current) setBusy(false)
    },
    [refresh],
  )

  /** Mounts a folder; a refusal is given back, to be shown where the folder was chosen. */
  const mountFolder = useCallback(
    async (folderId: DriveId): Promise<MountResult> => {
      setActionError(null)
      setNotice(null)
      try {
        await createDriveMount(orgId, kbId, folderId)
      } catch (error) {
        return { ok: false, error }
      }
      if (mounted.current) setNotice('mounted')
      await refresh()
      return { ok: true }
    },
    [orgId, kbId, refresh],
  )

  const sync = useCallback(
    (mountId: string) =>
      run(async () => {
        const { status } = await syncDriveMount(orgId, kbId, mountId)
        return status === 'requested' ? 'sync_requested' : 'sync_already_pending'
      }),
    [run, orgId, kbId],
  )

  const takeOver = useCallback(
    (mountId: string) =>
      run(async () => {
        await takeOverDriveMount(orgId, kbId, mountId)
        return 'taken_over'
      }),
    [run, orgId, kbId],
  )

  /** FR-14: the caller asked for a confirmation. */
  const unmount = useCallback(
    (mountId: string) =>
      run(async () => {
        await deleteDriveMount(orgId, kbId, mountId)
        return 'unmounted'
      }),
    [run, orgId, kbId],
  )

  return { state, busy, actionError, notice, mountFolder, sync, takeOver, unmount }
}
