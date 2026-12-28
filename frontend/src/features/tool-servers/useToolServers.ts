import { useCallback, useEffect, useRef, useState } from 'react'
import { listToolServers, type ToolServersAdmin } from '../../lib/api'
import { errorMessage } from '../../lib/errors'

export function useToolServers(orgId: string) {
  const [data, setData] = useState<ToolServersAdmin | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const locked = useRef(false)
  const run = useCallback(async (action?: () => Promise<unknown>) => {
    if (locked.current) return false
    locked.current = true
    setBusy(true)
    setError(null)
    try {
      await action?.()
      setData(await listToolServers(orgId))
      return true
    } catch (e) {
      setError(errorMessage(e))
      return false
    } finally {
      locked.current = false
      setBusy(false)
    }
  }, [orgId])
  useEffect(() => {
    let active = true
    listToolServers(orgId).then((value) => {
      if (active) setData(value)
    }).catch((e: unknown) => {
      if (active) setError(errorMessage(e))
    })
    return () => { active = false }
  }, [orgId])
  return { data, error, busy, run }
}
