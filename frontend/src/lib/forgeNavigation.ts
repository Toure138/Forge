import { createContext, useContext } from 'react'
import type { ForgeScreen, FoundKind } from './api'

/** Those of the menu: the regular tasks are shown where they are asked for (spec 063). */
export type MenuScreen = Exclude<ForgeScreen, 'regular_tasks'>

/** Where an action of a discussion with « Forge » is done (spec 040): always a screen. */
export type Destination =
  | { to: 'screen'; screen: MenuScreen }
  /** `answers`: those already in the request; the person reads them again. */
  | { to: 'launch'; workflowId: string; answers: readonly (string | null)[] }
  | { to: 'describe'; need: string }
  | { to: 'new_agent'; instructions: string }
  /** A conversation with an assistant (spec 049). */
  | { to: 'assistant'; id: string }
  | { to: 'item'; kind: FoundKind; id: string; knowledgeBaseId: string | null }

export interface ForgeNavigation {
  /** Whether the menu has this screen. */
  offers: (screen: MenuScreen) => boolean
  open: (destination: Destination) => void
  /** « Applications » (spec 051); none: this person has no such screen. */
  openApplications?: () => void
}

const ForgeNavigationContext = createContext<ForgeNavigation | null>(null)

/** Given by the application shell around the chat. */
export const ForgeNavigationProvider = ForgeNavigationContext.Provider

/** Null outside the shell: nothing can be opened. */
export function useForgeNavigation(): ForgeNavigation | null {
  return useContext(ForgeNavigationContext)
}
