import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type KnowledgeBaseAdminItem,
  type KnowledgeBaseLevel,
  type KnowledgeBaseRole,
  addKnowledgeBaseMember,
  changeKnowledgeBaseLevel,
  changeKnowledgeBaseMemberRole,
  deleteKnowledgeBase,
  listKnowledgeBasesForAdministration,
} from '../../lib/api'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'

export type AdminKnowledgeBasesState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; items: KnowledgeBaseAdminItem[] }

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

async function fetchItems(orgId: string): Promise<AdminKnowledgeBasesState> {
  try {
    return { status: 'ready', items: await listKnowledgeBasesForAdministration(orgId) }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

/** Same normalization as the server for the comparison with a member's address. */
export function normalizeEmail(email: string): string {
  return email.trim().toLowerCase()
}

/**
 * Every base of the organization, metadata only (`knowledge_bases:administer`, FR-10), and what an
 * Owner or Admin of the organization may do on any base without being a member (FR-11, FR-12):
 * delete it, designate a base Owner, add oneself, change its level. After each action the list is
 * read again (badge « sans propriétaire », members) and `onChanged` is called: my own bases may
 * have changed.
 */
export function useAdminKnowledgeBases(orgId: string, onChanged: () => void) {
  const [state, setState] = useState<AdminKnowledgeBasesState>({ status: 'loading' })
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
    return () => {
      mounted = false
    }
  }, [orgId])

  /** Runs an action, then reloads; on failure keeps the code (and reloads if the base is gone). */
  const run = useCallback(
    async (action: () => Promise<unknown>, done: string): Promise<boolean> => {
      setBusy(true)
      setActionError(null)
      setNotice(null)
      try {
        await action()
      } catch (error) {
        setActionError(codeOf(error))
        if (error instanceof ApiError && error.status === 404) setState(await fetchItems(orgId))
        setBusy(false)
        return false
      }
      setState(await fetchItems(orgId))
      setNotice(done)
      setBusy(false)
      onChangedRef.current()
      return true
    },
    [orgId],
  )

  const remove = useCallback(
    (item: KnowledgeBaseAdminItem) =>
      run(() => deleteKnowledgeBase(orgId, item.id), `Base « ${item.name} » supprimée.`),
    [orgId, run],
  )

  /** FR-12: adds myself with the role I chose (the server records « accès administrateur »). */
  const addSelf = useCallback(
    (item: KnowledgeBaseAdminItem, email: string, role: KnowledgeBaseRole) =>
      run(
        () => addKnowledgeBaseMember(orgId, item.id, normalizeEmail(email), role),
        `Vous êtes membre de « ${item.name} ».`,
      ),
    [orgId, run],
  )

  /**
   * FR-11: a member of the base becomes its Owner (role change); anyone else eligible is added as
   * its Owner (the server answers `member_not_eligible` otherwise).
   */
  const designateOwner = useCallback(
    (item: KnowledgeBaseAdminItem, email: string) => {
      const address = normalizeEmail(email)
      const member = item.members.find((m) => normalizeEmail(m.email) === address)
      return run(
        () =>
          member === undefined
            ? addKnowledgeBaseMember(orgId, item.id, address, 'owner')
            : changeKnowledgeBaseMemberRole(orgId, item.id, member.user_id, 'owner'),
        `${address} est Propriétaire de base de « ${item.name} ».`,
      )
    },
    [orgId, run],
  )

  const changeLevel = useCallback(
    (item: KnowledgeBaseAdminItem, level: KnowledgeBaseLevel) =>
      run(
        () => changeKnowledgeBaseLevel(orgId, item.id, level),
        `Niveau de « ${item.name} » : ${LEVEL_LABELS[level]}.`,
      ),
    [orgId, run],
  )

  return { state, busy, actionError, notice, remove, addSelf, designateOwner, changeLevel }
}
