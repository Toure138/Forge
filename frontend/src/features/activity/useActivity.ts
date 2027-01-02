import { useCallback, useEffect, useRef, useState } from 'react'
import { type Activity, getActivity, seeMission } from '../../lib/api'

const NONE: Activity = { running: null, unseen: [], waiting: [], runs: [], regular: [] }
const AT_WORK_MS = 10_000
const IDLE_MS = 60_000

/**
 * What Forge does, will do and waits for, for me (spec 064), in the active organization; among it,
 * my Missions outside of their conversations (spec 059, FR-5, FR-6). Read again at each `moment`
 * (another screen, another conversation), when the page comes back in sight, and often while one
 * works or waits, or while the panel is open (`isShown`). A reading that fails keeps what was
 * known; without the permission, nothing is asked.
 */
export function useActivity(orgId: string, enabled: boolean, moment: unknown, isShown = false) {
  const [activity, setActivity] = useState(NONE)
  const isAtWork = isShown || activity.running !== null || activity.waiting.length > 0

  /** The reading in progress: a later one replaces it. */
  const reading = useRef<AbortController | null>(null)
  const read = useCallback(() => {
    if (!enabled) return
    reading.current?.abort()
    const controller = new AbortController()
    reading.current = controller
    getActivity(orgId, controller.signal).then(
      (now) => {
        if (!controller.signal.aborted) setActivity(now)
      },
      () => undefined,
    )
  }, [orgId, enabled])

  useEffect(() => {
    read()
    return () => reading.current?.abort()
    // Opening the panel reads it again: what it kept may be a minute old.
  }, [read, moment, isShown])
  useEffect(() => {
    const timer = window.setInterval(
      () => {
        // Out of sight, it is read on its way back.
        if (document.visibilityState === 'visible') read()
      },
      isAtWork ? AT_WORK_MS : IDLE_MS,
    )
    const onBack = () => {
      if (document.visibilityState === 'visible') read()
    }
    window.addEventListener('focus', onBack)
    document.addEventListener('visibilitychange', onBack)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onBack)
      document.removeEventListener('visibilitychange', onBack)
    }
  }, [read, isAtWork])

  /** I know how it ended. One that could not be told to the server comes back. */
  const see = useCallback(
    (missionId: string) => {
      setActivity((known) => ({
        ...known,
        unseen: known.unseen.filter((one) => one.mission_id !== missionId),
      }))
      seeMission(orgId, missionId).catch(() => undefined)
    },
    [orgId],
  )

  return { activity, see, read }
}
