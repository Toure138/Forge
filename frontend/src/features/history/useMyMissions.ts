import { useCallback, useEffect, useRef, useState } from 'react'
import { type MyMissions, listMyMissions, seeMission } from '../../lib/api'

const NONE: MyMissions = { running: null, unseen: [] }
const AT_WORK_MS = 10_000
const IDLE_MS = 60_000

/**
 * My Missions outside of their conversations (spec 059, FR-5, FR-6), in the active organization: the
 * one at work, and those that ended without me. Read again at each `moment` (another screen, another
 * conversation), when the page comes back in sight, and often while one works. A reading that fails
 * keeps what was known; without the permission, nothing is asked.
 */
export function useMyMissions(orgId: string, enabled: boolean, moment: unknown) {
  const [mine, setMine] = useState(NONE)
  const isAtWork = mine.running !== null

  /** The reading in progress: a later one replaces it. */
  const reading = useRef<AbortController | null>(null)
  const read = useCallback(() => {
    if (!enabled) return
    reading.current?.abort()
    const controller = new AbortController()
    reading.current = controller
    listMyMissions(orgId, controller.signal).then(
      (now) => {
        if (!controller.signal.aborted) setMine(now)
      },
      () => undefined,
    )
  }, [orgId, enabled])

  useEffect(() => {
    read()
    return () => reading.current?.abort()
  }, [read, moment])
  useEffect(() => {
    const timer = window.setInterval(read, isAtWork ? AT_WORK_MS : IDLE_MS)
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
      setMine((known) => ({
        ...known,
        unseen: known.unseen.filter((one) => one.mission_id !== missionId),
      }))
      seeMission(orgId, missionId).catch(() => undefined)
    },
    [orgId],
  )

  return { mine, see }
}
