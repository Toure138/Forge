import { type RefObject, createContext } from 'react'
import type { Activity, RegularTask } from '../../lib/api'

/** Paused by Forge, and not by the person: they have something to decide (spec 064, FR-2). */
export function needsMe({ status, reason }: RegularTask): boolean {
  return status === 'paused' && reason !== 'person'
}

/** How many things wait for the person. */
export function toValidate({ running, waiting, runs, regular }: Activity): number {
  const asks = running?.asks === true ? 1 : 0
  return asks + waiting.length + runs.length + regular.filter(needsMe).length
}

/** The button of the panel, given by the shell to the header of a discussion. */
export interface ActivityToggle {
  open: boolean
  count: number
  toggle: () => void
  buttonRef: RefObject<HTMLButtonElement | null>
}

/** Null: no panel here. */
export const ActivityToggleContext = createContext<ActivityToggle | null>(null)
