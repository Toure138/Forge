import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  DRIVE_EXPORT_AUTHORIZE_URL,
  getDriveExportConnection,
  startDriveExportAuthorization,
} from '../../lib/api'
import { AUTHORIZATIONS, type PersonalAuthorization } from '../../lib/personalSources'

export type GoogleAuthorizationState =
  | { status: 'idle' }
  | { status: 'starting' }
  /** Google's page is open apart; `blocked`: the browser refused the window, a link opens it. */
  | { status: 'waiting'; blocked: boolean }
  /** Five minutes went by without the authorization. */
  | { status: 'expired' }
  | { status: 'failed'; code: string }

const EVERY_MS = 2_000
const AT_MOST_MS = 5 * 60_000

/**
 * The authorization to send (spec 022, FR-17, FR-22), given in a window apart so that the result,
 * which exists only in this page, is not lost. The server prepares it (POST, CSRF), then the window
 * goes to the FIXED address of Forge that redirects to Google. My authorization is read again every
 * 2 seconds, 5 minutes at most; once given, `onAuthorized` is called once. Leaving stops it.
 */
export function useGoogleAuthorization(kind: 'export' | PersonalAuthorization, onAuthorized: () => void) {
  const [state, setState] = useState<GoogleAuthorizationState>({ status: 'idle' })
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  /** Each start, cancel or departure makes the previous reading obsolete. */
  const round = useRef(0)
  const latest = useRef(onAuthorized)
  useEffect(() => {
    latest.current = onAuthorized
  })

  const stop = useCallback(() => {
    round.current += 1
    if (timer.current !== null) clearTimeout(timer.current)
    timer.current = null
  }, [])

  useEffect(() => stop, [stop])

  const start = useCallback(async () => {
    stop()
    const mine = round.current
    setState({ status: 'starting' })
    try {
      await (kind === 'export' ? startDriveExportAuthorization() : AUTHORIZATIONS[kind].start())
    } catch (error) {
      if (round.current === mine) {
        setState({ status: 'failed', code: error instanceof ApiError ? error.code : 'unknown' })
      }
      return
    }
    if (round.current !== mine) return
    const opened = window.open(kind === 'export' ? DRIVE_EXPORT_AUTHORIZE_URL : AUTHORIZATIONS[kind].authorizeUrl, 'forge-google-authorization', 'popup')
    setState({ status: 'waiting', blocked: opened === null })
    const deadline = Date.now() + AT_MOST_MS

    const poll = () => {
      timer.current = setTimeout(() => {
        void (kind === 'export' ? getDriveExportConnection() : AUTHORIZATIONS[kind].read())
          .then((connection) => connection.status === 'active')
          // A reading that fails is tried again at the next turn.
          .catch(() => false)
          .then((given) => {
            if (round.current !== mine) return
            if (given) {
              stop()
              setState({ status: 'idle' })
              latest.current()
            } else if (Date.now() + EVERY_MS > deadline) {
              stop()
              setState({ status: 'expired' })
            } else poll()
          })
      }, EVERY_MS)
    }
    poll()
  }, [stop, kind])

  const cancel = useCallback(() => {
    stop()
    setState({ status: 'idle' })
  }, [stop])

  return { state, start, cancel }
}
