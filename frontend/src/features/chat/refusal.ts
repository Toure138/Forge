import { createContext, useContext } from 'react'
import { ApiError, type SpendingRefusal } from '../../lib/api'
import { messageFor } from '../../lib/errors'

export const SPENDING_LIMIT = 'spending_limit_reached'

/** Why the server refused, or why a run failed: shown by `useRefusalMessage`. */
export interface Refusal {
  code: string
  /** The limit reached (spec 013), when the server gave its details. */
  spending?: SpendingRefusal
}

export function refusal(code: string, spending: SpendingRefusal | null = null): Refusal {
  return spending === null ? { code } : { code, spending }
}

/** `spending:manage` in the active organization, given by `ChatPanel`; false when unknown. */
export const CanManageSpendingContext = createContext(false)

/** The words of a refusal: what to do about a limit depends on whether I can change it (FR-11). */
export function useRefusalMessage(): (refusal: Refusal, model?: string) => string {
  const canManageSpending = useContext(CanManageSpendingContext)
  return ({ code, spending }, model) => messageFor(code, { model, spending, canManageSpending })
}

/** `otherwise`: the code of what is not an answer of the server. */
export function refusalOf(error: unknown, otherwise: string): Refusal {
  return error instanceof ApiError ? refusal(error.code, error.spending) : { code: otherwise }
}

/**
 * A message refused by a spending limit before its stream: the server created nothing and kept
 * everything as it was (spec 013, FR-11, FR-14). So does the screen: the exchange goes away, and
 * the question goes back to the field.
 */
export function isSpendingRefusal(error: unknown): boolean {
  return error instanceof ApiError && error.code === SPENDING_LIMIT
}
