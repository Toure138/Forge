import { useCallback, useEffect, useRef, useState } from 'react'
import { type ConversationView, type KnowledgeBaseSummary, forgeStart } from '../../lib/api'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { MAX_CONVERSATION_KNOWLEDGE_BASES } from './KnowledgeBasePicker'

const keyOf = (ids: readonly string[]) => ids.toSorted().join('\n')

/**
 * The bases of a discussion with « Forge » (spec 040, FR-5, FR-6), which may change at any time. A
 * new one starts with those that the server gives, never a confidential one: the person adds it,
 * once told that the discussion then stays confidential.
 *
 * `enabled` false, without `knowledge_bases:use`: none, and nothing is asked.
 */
export function useForgeBases(orgId: string, enabled: boolean, initial?: ConversationView) {
  const mine = useKnowledgeBases(orgId, enabled)
  const known = initial?.knowledge_bases?.ids ?? null
  /** Null until a new discussion has those of the last one. */
  const [chosen, setChosen] = useState<readonly string[] | null>(
    initial === undefined && enabled ? null : (known ?? []),
  )
  const [asking, setAsking] = useState<KnowledgeBaseSummary | null>(null)
  /** Something confidential was read: whatever is taken away. */
  const [confidential, setConfidential] = useState(initial?.confidential ?? false)
  /** Those that the server knows for this discussion. */
  const kept = useRef<string | null>(initial === undefined ? null : keyOf(known ?? []))
  const [starts, setStarts] = useState(0)

  const isNew = initial === undefined
  useEffect(() => {
    if (!isNew || !enabled) return
    let active = true
    forgeStart(orgId).then(
      (bases) => active && setChosen((now) => now ?? bases.map((base) => base.id)),
      // The person chooses them.
      () => active && setChosen((now) => now ?? []),
    )
    return () => {
      active = false
    }
  }, [orgId, enabled, isNew, starts])

  const list = mine.state.status === 'ready' ? mine.state.bases : []
  const ids = chosen ?? []
  const isConfidential = (id: string) =>
    list.some((base) => base.id === id && base.level === 'confidential')

  const change = (next: readonly string[]) => {
    const added = next.find((id) => !ids.includes(id))
    const base = list.find((one) => one.id === added)
    if (base?.level === 'confidential' && !confidential && !ids.some(isConfidential)) {
      setAsking(base)
      return
    }
    setAsking(null)
    setChosen(next)
  }

  /** The server has accepted a message sent with these bases. */
  const keep = useCallback((sent: readonly string[], areConfidential: boolean) => {
    kept.current = keyOf(sent)
    if (areConfidential) setConfidential(true)
  }, [])

  const { reload } = mine
  const reset = () => {
    kept.current = null
    setChosen(enabled ? null : [])
    setAsking(null)
    setConfidential(false)
    setStarts((count) => count + 1)
    void reload()
  }

  return {
    state: mine.state,
    ready: chosen !== null,
    ids,
    names: list.filter((base) => ids.includes(base.id)).map((base) => base.name),
    confidential,
    canAdd: ids.length < MAX_CONVERSATION_KNOWLEDGE_BASES,
    asking,
    change,
    /** The second gesture, for a confidential base. */
    confirm: () => {
      if (asking !== null) setChosen([...ids, asking.id])
      setAsking(null)
    },
    cancel: () => setAsking(null),
    hasConfidential: (some: readonly string[]) => some.some(isConfidential),
    /** What to send: nothing when the server has them already. */
    toSend: (some: readonly string[]) => (!enabled || keyOf(some) === kept.current ? null : some),
    keep,
    reset,
  }
}
