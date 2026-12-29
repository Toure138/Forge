import { useState } from 'react'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import type { ConversationStart } from './useChat'
import { canStartConversation, useUsableModels } from './useUsableModels'

/**
 * What a conversation with an agent of Forge that reads my bases starts with (`rag`, `analyst`):
 * the bases, chosen among mine, then a model among those usable for them. `reset` asks for both
 * again, and reads the two lists again. `confidentialFile`: as for `useUsableModels`.
 */
export function useBasesAndModel(orgId: string, agent: string, confidentialFile?: boolean) {
  const bases = useKnowledgeBases(orgId)
  const [chosen, setChosen] = useState<string[]>([])
  const usable = useUsableModels(
    orgId,
    { kind: 'builtin', name: agent },
    chosen,
    undefined,
    confidentialFile,
  )
  const hasModel = canStartConversation(usable.state, usable.selected)

  const start: ConversationStart = {
    modelId: usable.selected ?? undefined,
    knowledgeBaseIds: chosen,
  }
  const names =
    bases.state.status === 'ready'
      ? bases.state.bases.filter((b) => chosen.includes(b.id)).map((b) => b.name)
      : []
  return {
    bases: bases.state,
    chosen,
    choose: setChosen,
    usable,
    start,
    canStart: chosen.length > 0 && hasModel,
    /** Spec 017 (FR-3): a file may start the conversation, with or without a base. */
    canStartWithFile: hasModel,
    hasFile: confidentialFile !== undefined,
    /** The names of the chosen bases, in the order of my bases (plain text). */
    names,
    /** The same, for the message field. */
    summary: names.length === 0 ? [] : [`Bases : ${names.join(', ')}`],
    reset: () => {
      setChosen([])
      usable.reload()
      void bases.reload()
    },
  }
}
