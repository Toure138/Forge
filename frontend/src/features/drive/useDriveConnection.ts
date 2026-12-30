import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  DRIVE_AUTHORIZE_URL,
  type DriveConnection,
  disconnectDrive,
  getDriveConnection,
  startDriveAuthorization,
} from '../../lib/api'
import { PERSONAL_SOURCES } from '../../lib/personalSources'

export type DriveConnectionView =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; connection: DriveConnection }

export type MyDrive = ReturnType<typeof useDriveConnection>

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/**
 * My own Drive connection (FR-8, FR-59): it belongs to me, not to the active organization, and
 * nobody else sees it. `connect` asks the server to prepare the authorization, then navigates to
 * the FIXED address of Forge that redirects to Google (never to an address given by an answer).
 */
export function useDriveConnection() {
  const [state, setState] = useState<DriveConnectionView>({ status: 'loading' })
  /** An authorization to read a source of mine is left (specs 023 and 029). */
  const [hasPersonal, setHasPersonal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const mounted = useRef(true)

  const show = useCallback((next: DriveConnectionView) => {
    if (mounted.current) setState(next)
  }, [])

  /** Reads the status again; what is shown stays until the answer. */
  const reload = useCallback(
    () =>
      getDriveConnection()
        .then(async (connection) => {
          show({ status: 'ready', connection })
          if (!connection.can_connect && connection.state === 'not_connected') {
            const left = await Promise.all(
              Object.values(PERSONAL_SOURCES).map(({ read }) =>
                read().then((mine) => mine.status !== 'none', () => false),
              ),
            )
            if (mounted.current) setHasPersonal(left.includes(true))
          }
        })
        .catch((error: unknown) => show({ status: 'error', code: codeOf(error) })),
    [show],
  )

  useEffect(() => {
    mounted.current = true
    void reload()
    return () => {
      mounted.current = false
    }
  }, [reload])

  const run = useCallback(async (action: () => Promise<void>): Promise<boolean> => {
    setBusy(true)
    setActionError(null)
    try {
      await action()
      return true
    } catch (error) {
      if (mounted.current) setActionError(codeOf(error))
      return false
    } finally {
      if (mounted.current) setBusy(false)
    }
  }, [])

  /** Connect or renew: the same authorization, which keeps the mounted folders (FR-8). */
  const connect = useCallback(
    () =>
      run(async () => {
        await startDriveAuthorization()
        window.location.assign(DRIVE_AUTHORIZE_URL)
      }),
    [run],
  )

  /** FR-9: the caller asked for a confirmation. */
  const disconnect = useCallback(
    () =>
      run(async () => {
        await disconnectDrive()
        await reload()
      }),
    [run, reload],
  )

  return { state, hasPersonal, busy, actionError, reload, connect, disconnect }
}
