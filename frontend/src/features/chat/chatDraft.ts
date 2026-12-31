import { createContext } from 'react'

/** An agent of the list, for « @ »: its name is untrusted, React text only. */
export interface AgentChoice {
  key: string
  name: string
  /** Whose it is, or null for one of Forge. */
  note: string | null
  /** The person keeps it at hand (spec 050). */
  isFavorite: boolean
}

/** Where the focus goes once another agent is shown: the message field, or « Outils ». */
export type Arrival = 'field' | 'add'

/**
 * What stays when the agent changes (spec 016, FR-7, FR-9), since each agent has its own
 * conversation: what is typed, and the files chosen from the assistant, which takes none. Never
 * written anywhere else than here.
 */
export function createDraftMemory() {
  let text = ''
  let files: readonly File[] = []
  let arrival: Arrival | null = null
  let publicData = false
  return {
    text: () => text,
    keepText: (value: string) => {
      text = value
    },
    giveFiles: (value: readonly File[]) => {
      files = value
    },
    /** Once: they are then those of the conversation that took them. */
    takeFiles: () => {
      const given = files
      files = []
      return given
    },
    arriveAt: (value: Arrival | null) => {
      arrival = value
    },
    takeArrival: () => {
      const asked = arrival
      arrival = null
      return asked
    },
    /** The next discussion opens with the public data (spec 051): once. */
    askPublicData: () => {
      publicData = true
    },
    takePublicData: () => {
      const asked = publicData
      publicData = false
      return asked
    },
  }
}

export interface ChatDraft {
  memory: ReturnType<typeof createDraftMemory>
  agents: readonly AgentChoice[]
  /** The agent shown now. */
  current: string
  choose: (key: string, arrival: Arrival) => void
}

/** The same for the whole organization shown: what is typed is there on the way back from another
 * screen (spec 050, FR-6). Null in a trial, which keeps its own. */
export const DraftMemoryContext = createContext<ReturnType<typeof createDraftMemory> | null>(null)

/** Null where the agent cannot change: a conversation opened again. */
export const ChatDraftContext = createContext<ChatDraft | null>(null)

/** Told when a conversation starts, then after each answer: the recent ones have changed. */
export const ConversationChangedContext = createContext<() => void>(() => {})
