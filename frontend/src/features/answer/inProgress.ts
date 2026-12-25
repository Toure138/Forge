import { createContext } from 'react'

/** Whether the answer still arrives, or waits to be verified: nothing in it can be used (FR-25). */
export const InProgress = createContext(false)
