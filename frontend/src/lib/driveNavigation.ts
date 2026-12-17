import { createContext, useContext } from 'react'

const OpenMyDriveContext = createContext<(() => void) | null>(null)

/** Given by the application shell around its screens: `value` shows « Mon Drive ». */
export const OpenMyDriveProvider = OpenMyDriveContext.Provider

/**
 * How a screen gives direct access to « Mon Drive » (FR-43: next to a notice or a refusal that
 * asks to connect the Drive). Null outside the shell: no button is shown.
 */
export function useOpenMyDrive(): (() => void) | null {
  return useContext(OpenMyDriveContext)
}
