import { createContext } from 'react'

/** The numbers of an answer that open a calculation of Forge, not a source (spec 035). */
export const CalculatedNumbers = createContext<ReadonlySet<number>>(new Set())
