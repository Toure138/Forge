import { createContext, useContext } from 'react'

const SaveAsMethodContext = createContext<((missionId: string) => void) | null>(null)

/** Given by the application shell around the chat: `value` opens the editor of a method that comes
 * from a Mission; null without `workflows:use`. */
export const SaveAsMethodProvider = SaveAsMethodContext.Provider

/** How a Mission that worked becomes a method (spec 039, FR-1). Null: no button is shown. */
export function useSaveAsMethod(): ((missionId: string) => void) | null {
  return useContext(SaveAsMethodContext)
}
