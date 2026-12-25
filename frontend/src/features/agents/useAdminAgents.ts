import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type ConfiguredAgentAdminItem,
  type Member,
  type WorkflowAdminItem,
  assignConfiguredAgentOwner,
  assignWorkflowOwner,
  deleteConfiguredAgent,
  deleteWorkflow,
  listConfiguredAgentsForAdministration,
  listMembers,
  listWorkflowsForAdministration,
} from '../../lib/api'
import { codeOf } from './useConfiguredAgents'

/** An agent, whose `kind` the server gives, or a workflow: `kind` chooses the route of an action. */
export type AdminItem = ConfiguredAgentAdminItem | (WorkflowAdminItem & { kind: 'workflow' })

/** One of the two views of the server: each may fail without the other. */
export type AdminView = 'agents' | 'workflows'

export type AdminViewState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; items: AdminItem[] }

export type MembersState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; members: Member[] }

const LOADING = { status: 'loading' } as const
const NONE: AdminViewState = { status: 'ready', items: [] }

async function fetchView(orgId: string, view: AdminView): Promise<AdminViewState> {
  try {
    if (view === 'agents') {
      return { status: 'ready', items: await listConfiguredAgentsForAdministration(orgId) }
    }
    const workflows = await listWorkflowsForAdministration(orgId)
    return { status: 'ready', items: workflows.map((w) => ({ ...w, kind: 'workflow' })) }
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

function isGone(error: unknown): boolean {
  return ['agent_not_found', 'not_found'].includes(codeOf(error))
}

/**
 * Every agent of the organization, metadata only (`configured_agents:administer`, FR-16), and every
 * workflow (`workflows:administer`: `withWorkflows`, spec 020, FR-14); the members to choose an
 * owner among, and the two actions of an administrator. After each, its view is read again and
 * `onChanged` is called: my own agents or workflows may have changed.
 */
export function useAdminAgents(
  orgId: string,
  withWorkflows: boolean,
  onChanged: (view: AdminView) => void,
) {
  const [agents, setAgents] = useState<AdminViewState>(LOADING)
  const [workflows, setWorkflows] = useState<AdminViewState>(LOADING)
  const [members, setMembers] = useState<MembersState>(LOADING)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const onChangedRef = useRef(onChanged)
  useEffect(() => {
    onChangedRef.current = onChanged
  })

  useEffect(() => {
    let mounted = true
    void fetchView(orgId, 'agents').then((next) => mounted && setAgents(next))
    if (withWorkflows) {
      void fetchView(orgId, 'workflows').then((next) => mounted && setWorkflows(next))
    }
    void fetchMembers(orgId).then((next) => mounted && setMembers(next))
    return () => {
      mounted = false
    }
  }, [orgId, withWorkflows])

  const reload = useCallback(
    async (view: AdminView) => {
      const next = await fetchView(orgId, view)
      if (view === 'agents') setAgents(next)
      else setWorkflows(next)
    },
    [orgId],
  )

  const retry = useCallback(
    (view: AdminView) => {
      if (view === 'agents') setAgents(LOADING)
      else setWorkflows(LOADING)
      void reload(view)
    },
    [reload],
  )

  const forget = useCallback(() => {
    setActionError(null)
    setNotice(null)
  }, [])

  /**
   * Runs an action on `item`, then reads its view again; false when it is refused. An item already
   * gone is told by the notice: its sheet goes with it.
   */
  const run = useCallback(
    async (item: AdminItem, action: () => Promise<unknown>, done: string): Promise<boolean> => {
      const view = item.kind === 'workflow' ? 'workflows' : 'agents'
      let outcome = done
      setBusy(true)
      forget()
      try {
        await action()
      } catch (error) {
        if (!isGone(error)) {
          setActionError(codeOf(error))
          setBusy(false)
          return false
        }
        outcome = `« ${item.name} » n'est plus disponible.`
      }
      await reload(view)
      setNotice(outcome)
      setBusy(false)
      onChangedRef.current(view)
      return true
    },
    [reload, forget],
  )

  const remove = useCallback(
    (item: AdminItem) => {
      const request = item.kind === 'workflow' ? deleteWorkflow : deleteConfiguredAgent
      return run(item, () => request(orgId, item.id), `« ${item.name} » est supprimé.`)
    },
    [orgId, run],
  )

  const designate = useCallback(
    (item: AdminItem, userId: string, done: string) => {
      const request = item.kind === 'workflow' ? assignWorkflowOwner : assignConfiguredAgentOwner
      return run(item, () => request(orgId, item.id, userId), done)
    },
    [orgId, run],
  )

  return {
    agents,
    workflows: withWorkflows ? workflows : NONE,
    members,
    busy,
    actionError,
    notice,
    retry,
    forget,
    remove,
    designate,
  }
}
