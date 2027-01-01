import { useEffect, useState } from 'react'
import { listToolServerChoices, type ToolServerChoices } from '../../lib/api'

export function useToolServerChoices(orgId: string, enabled: boolean, initialId: string | null = null) {
  const [data, setData] = useState<ToolServerChoices | null>(null)
  const [selectedId, setSelectedId] = useState(initialId)
  const [version, setVersion] = useState(0)
  useEffect(() => {
    if (!enabled) return
    let active = true
    listToolServerChoices(orgId).then((value) => {
      if (active) setData(value)
    }).catch(() => {
      if (active) setData({ available: false, servers: [] })
    })
    return () => { active = false }
  }, [orgId, enabled, version])
  const servers = data?.available ? data.servers : []
  return { servers, selected: servers.find((item) => item.id === selectedId) ?? null,
    select: setSelectedId, reload: () => setVersion((v) => v + 1), reset: () => { setSelectedId(null); setVersion((v) => v + 1) } }
}
