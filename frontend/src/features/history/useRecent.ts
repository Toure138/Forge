import { useEffect, useState } from 'react'
import { type HistoryEntry, listHistory } from '../../lib/api'

/** Spec 016, FR-11: the others are in « Historique ». */
const MOST = 8

/**
 * My last conversations in the active organization, read again at each `version`. None without
 * the permission (then nothing is asked), nor when they cannot be read: the menu goes without them.
 */
export function useRecent(orgId: string, enabled: boolean, version: number): HistoryEntry[] {
  const [entries, setEntries] = useState<HistoryEntry[]>([])
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    listHistory(orgId, '', null, controller.signal).then(
      (page) => {
        if (!controller.signal.aborted) setEntries(page.entries.slice(0, MOST))
      },
      () => {
        if (!controller.signal.aborted) setEntries([])
      },
    )
    return () => controller.abort()
  }, [orgId, enabled, version])
  return enabled ? entries : []
}
