import { type RefObject, createContext, useContext } from 'react'

export interface AppMenu {
  /** Open over the screen (phone, tablet); from `wide`, the menu is always shown beside it. */
  open: boolean
  /** On a wide window, put away until its button is pressed (spec 050, FR-4). */
  folded: boolean
  show: () => void
  /** Closes the open menu and gives the focus back to its button; nothing when it is not open. */
  close: () => void
  /** The button that opens the menu, in the header of the screen shown (`PageHeader`). */
  buttonRef: RefObject<HTMLButtonElement | null>
  /** Focuses this button once the screen has changed: the entries of a closed menu cannot be. */
  focusButton: () => void
  /** Where the active organization puts its sections. */
  sections: HTMLElement | null
}

export const AppMenuContext = createContext<AppMenu | null>(null)

/** Null outside the application frame (a screen rendered alone). */
export function useAppMenu(): AppMenu | null {
  return useContext(AppMenuContext)
}
