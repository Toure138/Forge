import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  DRIVE_AUTHORIZE_URL,
  DRIVE_EXPORT_AUTHORIZE_URL,
  getDriveConnection,
  getDriveExportConnection,
  startDriveAuthorization,
  startDriveExportAuthorization,
} from '../../lib/api'
import { AUTHORIZATIONS, type PersonalAuthorization } from '../../lib/personalSources'

/** To send to Google, to read my Drive (spec 053), or one of those that are given apart. */
export type GoogleAuthorization = 'export' | 'drive' | PersonalAuthorization

/** `authorizeUrl`: the fixed address of Forge that redirects to the publisher. */
export interface Authorization {
  authorizeUrl: string
  start: () => Promise<void>
  isGiven: () => Promise<boolean>
}

function callsOf(kind: GoogleAuthorization): Authorization {
  if (kind === 'export') {
    return {
      authorizeUrl: DRIVE_EXPORT_AUTHORIZE_URL,
      start: startDriveExportAuthorization,
      isGiven: async () => (await getDriveExportConnection()).status === 'active',
    }
  }
  if (kind === 'drive') {
    return {
      authorizeUrl: DRIVE_AUTHORIZE_URL,
      start: startDriveAuthorization,
      isGiven: async () => (await getDriveConnection()).state === 'connected',
    }
  }
  const { authorizeUrl, start, read } = AUTHORIZATIONS[kind]
  return { authorizeUrl, start, isGiven: async () => (await read()).status === 'active' }
}

export type GoogleAuthorizationState =
  | { status: 'idle' }
  | { status: 'starting' }
  /** Google's page is open apart; `blocked`: the browser refused the window, a link opens it. */
  | { status: 'waiting'; blocked: boolean }
  /** Five minutes went by without the authorization. */
  | { status: 'expired' }
  | { status: 'failed'; code: string }

/** The name of the window opened at Google. */
export const AUTHORIZATION_WINDOW = 'forge-google-authorization'
const EVERY_MS = 2_000
const AT_MOST_MS = 5 * 60_000

/**
 * The authorization to send (spec 022, FR-17, FR-22), given in a window apart so that the result,
 * which exists only in this page, is not lost. The server prepares it (POST, CSRF), then the window
 * goes to the FIXED address of Forge that redirects to Google. My authorization is read again every
 * 2 seconds, 5 minutes at most; once given, `onAuthorized` is called once. Leaving stops it.
 */
export function useGoogleAuthorization(kind: GoogleAuthorization, onAuthorized: () => void) {
  return useAuthorization(callsOf(kind), onAuthorized)
}

/** The same at any publisher (spec 056). */
export function useAuthorization(authorization: Authorization, onAuthorized: () => void) {
  const [state, setState] = useState<GoogleAuthorizationState>({ status: 'idle' })
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  /** Each start, cancel or departure makes the previous reading obsolete. */
  const round = useRef(0)
  const latest = useRef(onAuthorized)
  const calls = useRef(authorization)
  useEffect(() => {
    latest.current = onAuthorized
    calls.current = authorization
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
    const { authorizeUrl, start: prepare, isGiven } = calls.current
    try {
      await prepare()
    } catch (error) {
      if (round.current === mine) {
        setState({ status: 'failed', code: error instanceof ApiError ? error.code : 'unknown' })
      }
      return
    }
    if (round.current !== mine) return
    const opened = window.open(authorizeUrl, AUTHORIZATION_WINDOW, 'popup')
    setState({ status: 'waiting', blocked: opened === null })
    const deadline = Date.now() + AT_MOST_MS

    const poll = () => {
      timer.current = setTimeout(() => {
        void isGiven()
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
  }, [stop])

  const cancel = useCallback(() => {
    stop()
    setState({ status: 'idle' })
  }, [stop])

  return { state, start, cancel }
}
