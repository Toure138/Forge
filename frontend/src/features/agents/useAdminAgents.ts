import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type ConfiguredAgentAdminItem,
  type Member,
  assignConfiguredAgentOwner,
  deleteConfiguredAgent,
  listConfiguredAgentsForAdministration,
  listMembers,
} from '../../lib/api'
import { codeOf } from './useConfiguredAgents'

export type AdminAgentsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; items: ConfiguredAgentAdminItem[] }

export type MembersState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; members: Member[] }

async function fetchItems(orgId: string): Promise<AdminAgentsState> {
  try {
    return { status: 'ready', items: await listConfiguredAgentsForAdministration(orgId) }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

async function fetchMembers(orgId: string): Promise<MembersState> {
  try {
    return { status: 'ready', members: await listMembers(orgId) }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

/**
 * Every agent of the organization, metadata only (`configured_agents:administer`, FR-16), the
 * members to choose an owner among, and the two actions of an administrator. After each, the list
 * is read again and `onChanged` is called: my own agents may have changed.
 */
export function useAdminAgents(orgId: string, onChanged: () => void) {
  const [state, setState] = useState<AdminAgentsState>({ status: 'loading' })
  const [members, setMembers] = useState<MembersState>({ status: 'loading' })
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const onChangedRef = useRef(onChanged)
  useEffect(() => {
    onChangedRef.current = onChanged
  })

  useEffect(() => {
    let mounted = true
    void fetchItems(orgId).then((next) => mounted && setState(next))
    void fetchMembers(orgId).then((next) => mounted && setMembers(next))
    return () => {
      mounted = false
    }
  }, [orgId])

  const retry = useCallback(async () => {
    setState({ status: 'loading' })
    setState(await fetchItems(orgId))
  }, [orgId])

  const forget = useCallback(() => {
    setActionError(null)
    setNotice(null)
  }, [])

  /** Runs an action, then reads the list again, also when the agent was already gone. */
  const run = useCallback(
    async (action: () => Promise<unknown>, done: string): Promise<boolean> => {
      setBusy(true)
      forget()
      try {
        await action()
      } catch (error) {
        setActionError(codeOf(error))
        if (codeOf(error) === 'agent_not_found') setState(await fetchItems(orgId))
        setBusy(false)
        return false
      }
      setState(await fetchItems(orgId))
      setNotice(done)
      setBusy(false)
      onChangedRef.current()
      return true
    },
    [orgId, forget],
  )

  const remove = useCallback(
    (item: ConfiguredAgentAdminItem) =>
      run(() => deleteConfiguredAgent(orgId, item.id), `« ${item.name} » est supprimé.`),
    [orgId, run],
  )

  const designate = useCallback(
    (item: ConfiguredAgentAdminItem, userId: string, done: string) =>
      run(() => assignConfiguredAgentOwner(orgId, item.id, userId), done),
    [orgId, run],
  )

  return { state, members, busy, actionError, notice, retry, forget, remove, designate }
}
