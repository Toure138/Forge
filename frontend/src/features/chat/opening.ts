import type { ReactNode } from 'react'
import type { ConversationStart } from './useChat'

/**
 * A conversation that « Automatique » opens for a request (spec 038): nothing is left to choose,
 * and the request leaves by itself.
 */
export interface Opening {
  request: string
  start: ConversationStart
  /** What was chosen, at the top of the conversation. */
  line: ReactNode
  onNew: () => void
}
