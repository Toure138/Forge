/** Display labels of the workflows (spec 018). The rules of FR-5 have theirs in `errors.ts`. */
import type { WaitingRun, WorkflowBlock, WorkflowRunStep } from './api'
import { formatDeadline } from './format'

export const BLOCK_LABELS: Readonly<Record<WorkflowBlock, string>> = {
  ask: 'Demander',
  search: 'Chercher',
  read: 'Lire',
  write: 'Rédiger',
  approve: 'Faire valider',
}

/** « Lire : Lire chaque contrat »: the name of a step is written by a user, plain text. */
export function stepTitle(steps: readonly WorkflowRunStep[], index: number): string {
  const step = steps.at(index)
  return step === undefined ? 'Démarrage' : `${BLOCK_LABELS[step.block]} : ${step.name}`
}

/** « Attend votre accord, jusqu'à demain 9 h 12 » (FR-18). */
export function waitingLabel({ deadline }: Pick<WaitingRun, 'deadline'>): string {
  return `Attend votre accord, jusqu'à ${formatDeadline(deadline)}`
}

/** The runs that can still be approved: a list shown for long may hold one out of time. */
export function stillWaiting(runs: readonly WaitingRun[]): WaitingRun[] {
  const now = Date.now()
  return runs.filter((run) => Date.parse(run.deadline) > now)
}
