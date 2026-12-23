import { useState } from 'react'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import type { ConversationStart } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'

/**
 * What a conversation with an agent of Forge that reads my bases starts with (`rag`, `analyst`):
 * the bases, chosen among mine, then a model among those usable for them. `reset` asks for both
 * again, and reads the two lists again.
 */
export function useBasesAndModel(orgId: string, agent: string) {
  const bases = useKnowledgeBases(orgId)
  const [chosen, setChosen] = useState<string[]>([])
  const usable = useUsableModels(orgId, { kind: 'builtin', name: agent }, chosen)

  const start: ConversationStart = {
    modelId: usable.selected ?? undefined,
    knowledgeBaseIds: chosen,
  }
  return {
    bases: bases.state,
    chosen,
    choose: setChosen,
    usable,
    start,
    canStart: chosen.length > 0 && canStartConversation(usable.state, usable.selected),
    /** The names of the chosen bases, in the order of my bases (plain text). */
    names:
      bases.state.status === 'ready'
        ? bases.state.bases.filter((b) => chosen.includes(b.id)).map((b) => b.name)
        : [],
    reset: () => {
      setChosen([])
      usable.reload()
      void bases.reload()
    },
  }
}
