import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  type KnowledgeBaseLevel,
  type KnowledgeBaseSummary,
  createKnowledgeBase,
  listKnowledgeBases,
} from '../../lib/api'

export type KnowledgeBasesState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; bases: KnowledgeBaseSummary[] }

/** The outcome of a creation: the base created, or the error to show (an `ApiError` or not). */
export type CreateResult =
  | { ok: true; base: KnowledgeBaseSummary }
  | { ok: false; error: unknown }

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

async function fetchBases(orgId: string): Promise<KnowledgeBasesState> {
  try {
    return { status: 'ready', bases: await listKnowledgeBases(orgId) }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

const NONE: KnowledgeBasesState = { status: 'ready', bases: [] }

/**
 * My bases in the active organization (`knowledge_bases:use`, FR-4, FR-68), and their creation.
 * `enabled` false, without that permission: none, and nothing is asked.
 */
export function useKnowledgeBases(orgId: string, enabled = true) {
  const [state, setState] = useState<KnowledgeBasesState>(enabled ? { status: 'loading' } : NONE)

  useEffect(() => {
    if (!enabled) return
    let mounted = true
    void fetchBases(orgId).then((next) => mounted && setState(next))
    return () => {
      mounted = false
    }
  }, [orgId, enabled])

  /** Reloads the list (after an administration action that may change my memberships). */
  const reload = useCallback(async () => {
    if (enabled) setState(await fetchBases(orgId))
  }, [orgId, enabled])

  /** The level has no default (FR-55): the caller must have one chosen by the user. */
  const create = useCallback(
    async (name: string, level: KnowledgeBaseLevel): Promise<CreateResult> => {
      try {
        const detail = await createKnowledgeBase(orgId, name, level)
        const base: KnowledgeBaseSummary = {
          id: detail.id,
          name: detail.name,
          level: detail.level,
          my_role: detail.my_role,
          document_count: detail.document_count,
        }
        setState((prev) =>
          prev.status === 'ready' ? { ...prev, bases: [...prev.bases, base] } : prev,
        )
        return { ok: true, base }
      } catch (error) {
        return { ok: false, error }
      }
    },
    [orgId],
  )

  return { state, reload, create }
}
