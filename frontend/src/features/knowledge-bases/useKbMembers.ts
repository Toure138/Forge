import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type KnowledgeBaseLevel,
  type KnowledgeBaseMember,
  type KnowledgeBaseRole,
  addKnowledgeBaseMember,
  changeKnowledgeBaseLevel,
  changeKnowledgeBaseMemberRole,
  listKnowledgeBaseMembers,
  removeKnowledgeBaseMember,
} from '../../lib/api'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { normalizeEmail } from './useAdminKnowledgeBases'

export type KbMembersState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /** `version` changes at each reading: the rows drop the choices that were not applied. */
  | { status: 'ready'; members: KnowledgeBaseMember[]; version: number }

/** Where the last action happened, so that its result is shown next to it. */
export type ActionScope = 'members' | 'level'

export interface ActionOutcome {
  scope: ActionScope
  /** Set on a refusal (message from `messageFor`), otherwise `notice` is. */
  error: string | null
  notice: string | null
}

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

/**
 * The members and the level of a base (FR-5, FR-12, FR-55, FR-69). Reading needs `kb:read`; the
 * caller offers the actions from the base's `permissions` (`kb:manage`), the server checks again.
 * After each action the members are read again (a refused change shows what the server kept), and
 * `onChanged` is called after a success, or when the base is gone: the base itself (my
 * permissions, its level) may have changed.
 */
export function useKbMembers(
  orgId: string,
  kbId: string,
  initialLevel: KnowledgeBaseLevel,
  onChanged: () => void,
) {
  const [state, setState] = useState<KbMembersState>({ status: 'loading' })
  const [level, setLevel] = useState<KnowledgeBaseLevel>(initialLevel)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<ActionOutcome | null>(null)
  const version = useRef(0)
  const mounted = useRef(true)
  const onChangedRef = useRef(onChanged)
  useEffect(() => {
    onChangedRef.current = onChanged
  })
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  const fetchMembers = useCallback(async (): Promise<KbMembersState> => {
    try {
      const members = await listKnowledgeBaseMembers(orgId, kbId)
      version.current += 1
      return { status: 'ready', members, version: version.current }
    } catch (error) {
      return { status: 'error', code: codeOf(error) }
    }
  }, [orgId, kbId])

  useEffect(() => {
    let active = true
    void fetchMembers().then((next) => active && setState(next))
    return () => {
      active = false
    }
  }, [fetchMembers])

  /** Runs one action; the members are read again whatever its result. */
  const run = useCallback(
    async (
      scope: ActionScope,
      action: () => Promise<unknown>,
      done: string,
    ): Promise<boolean> => {
      setBusy(true)
      setOutcome(null)
      let ok = true
      let gone = false
      try {
        await action()
      } catch (error) {
        ok = false
        gone = error instanceof ApiError && error.code === 'knowledge_base_not_found'
        if (mounted.current) setOutcome({ scope, error: codeOf(error), notice: null })
      }
      const next = await fetchMembers()
      if (!mounted.current) return ok
      setState(next)
      if (ok) setOutcome({ scope, error: null, notice: done })
      setBusy(false)
      if (ok || gone) onChangedRef.current()
      return ok
    },
    [fetchMembers],
  )

  /** FR-6: the server refuses anyone who may not join (`member_not_eligible`). */
  const add = useCallback(
    (email: string, role: KnowledgeBaseRole) => {
      const address = normalizeEmail(email)
      return run(
        'members',
        () => addKnowledgeBaseMember(orgId, kbId, address, role),
        `${address} a été ajouté à la base.`,
      )
    },
    [orgId, kbId, run],
  )

  /** FR-7: the last base Owner may not be demoted (409 `last_knowledge_base_owner`). */
  const changeRole = useCallback(
    (member: KnowledgeBaseMember, role: KnowledgeBaseRole) =>
      run(
        'members',
        () => changeKnowledgeBaseMemberRole(orgId, kbId, member.user_id, role),
        `${member.name} est maintenant ${KB_ROLE_LABELS[role]}.`,
      ),
    [orgId, kbId, run],
  )

  /** FR-7: the last base Owner may not be removed either. */
  const remove = useCallback(
    (member: KnowledgeBaseMember) =>
      run(
        'members',
        () => removeKnowledgeBaseMember(orgId, kbId, member.user_id),
        `${member.name} a été retiré de la base.`,
      ),
    [orgId, kbId, run],
  )

  /**
   * T084: removing my own membership. After a success the base is no longer mine: nothing of it
   * is read again (the server would refuse), `true` lets the caller leave the screen; `busy`
   * stays until then. A refusal (the last Owner, FR-7) is shown like any other.
   */
  const leave = useCallback(
    async (member: KnowledgeBaseMember): Promise<boolean> => {
      setBusy(true)
      setOutcome(null)
      try {
        await removeKnowledgeBaseMember(orgId, kbId, member.user_id)
        return true
      } catch (error) {
        const next = await fetchMembers()
        if (!mounted.current) return false
        setOutcome({ scope: 'members', error: codeOf(error), notice: null })
        setState(next)
        setBusy(false)
        if (error instanceof ApiError && error.code === 'knowledge_base_not_found') {
          onChangedRef.current()
        }
        return false
      }
    },
    [orgId, kbId, fetchMembers],
  )

  /** FR-55: the caller asked for a confirmation; the level shown is the one the server returns. */
  const changeLevel = useCallback(
    (next: KnowledgeBaseLevel) =>
      run(
        'level',
        async () => {
          const base = await changeKnowledgeBaseLevel(orgId, kbId, next)
          if (mounted.current) setLevel(base.level)
        },
        `Niveau de la base : ${LEVEL_LABELS[next]}.`,
      ),
    [orgId, kbId, run],
  )

  return { state, level, busy, outcome, add, changeRole, remove, leave, changeLevel }
}
