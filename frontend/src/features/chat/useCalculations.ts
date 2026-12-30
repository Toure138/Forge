import { useState } from 'react'
import type { CalculationRef } from '../../lib/api'

export interface OpenedCalculation {
  n: number
  /** The number of the text that opened it: it gets the focus back. */
  returnTo?: HTMLElement
}

/** The calculations of a result (spec 035), one opened at a time, from the text or from their list. */
export function useCalculations(refs: readonly CalculationRef[]) {
  const [opened, setOpened] = useState<OpenedCalculation | null>(null)
  return {
    refs,
    opened,
    has: (n: number) => refs.some((one) => one.n === n),
    open: (n: number, returnTo?: HTMLElement) => setOpened({ n, returnTo }),
    close: () => {
      // The button of the list keeps the focus it has.
      opened?.returnTo?.focus()
      setOpened(null)
    },
  }
}
export type OpenedCalculations = ReturnType<typeof useCalculations>
