import { createContext } from 'react'
import type { AssistantGuideView } from '../../lib/api'

/** « Fais-en un assistant » under an answer (spec 049, FR-10); null: it is not offered. */
export const MakeAssistantContext = createContext<((messageId: string) => void) | null>(null)

/** What the person would recognize: the name proposed, else what they answered first. */
export function nameOf(guide: AssistantGuideView): string {
  const answers = guide.turns.map((turn) => turn.answer).filter((answer) => answer !== null)
  return guide.draft?.name ?? answers.at(0) ?? 'Mon assistant'
}
