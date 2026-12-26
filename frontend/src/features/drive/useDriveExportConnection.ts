import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type DriveExportConnection,
  getDriveExportConnection,
  removeDriveExportConnection,
} from '../../lib/api'

export type DriveExportView =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; connection: DriveExportConnection }

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/**
 * My authorization to send results to Google (spec 022, FR-19, FR-20): mine, whatever the active
 * organization, and apart from my Drive connection. `remove` withdraws it here and at Google; when
 * Google cannot be reached, it is withdrawn here all the same, and the code says so.
 */
export function useDriveExportConnection() {
  const [state, setState] = useState<DriveExportView>({ status: 'loading' })
  const [busy, setBusy] = useState(false)
  const mounted = useRef(true)

  const reload = useCallback(
    () =>
      getDriveExportConnection()
        .then((connection) => {
          if (mounted.current) setState({ status: 'ready', connection })
        })
        .catch((error: unknown) => {
          if (mounted.current) setState({ status: 'error', code: codeOf(error) })
        }),
    [],
  )

  useEffect(() => {
    mounted.current = true
    void reload()
    return () => {
      mounted.current = false
    }
  }, [reload])

  /** The code of the failure, or null; the status is read again in any case. */
  const remove = useCallback(async (): Promise<string | null> => {
    setBusy(true)
    let failure: string | null = null
    try {
      await removeDriveExportConnection()
    } catch (error) {
      failure = codeOf(error)
    }
    await reload()
    if (mounted.current) setBusy(false)
    return failure
  }, [reload])

  return { state, busy, reload, remove }
}
