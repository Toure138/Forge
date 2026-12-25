/** Display labels of the workflows (spec 018). The rules of FR-5 have theirs in `errors.ts`. */
import type {
  ConfiguredAgentScope,
  WaitingRun,
  WorkflowBlock,
  WorkflowRunStep,
} from './api'
import { formatDeadline } from './format'

export const BLOCK_LABELS: Readonly<Record<WorkflowBlock, string>> = {
  ask: 'Demander',
  search: 'Chercher',
  read: 'Lire',
  write: 'Rédiger',
  approve: 'Faire valider',
}

/** The blocks that call a model (018, FR-3). */
export const IS_PAID: Readonly<Record<WorkflowBlock, boolean>> = {
  ask: false,
  search: false,
  read: true,
  write: true,
  approve: false,
}

/** For the owner of a workflow (spec 020, FR-1). */
export const SCOPE_SENTENCES: Readonly<Record<ConfiguredAgentScope, string>> = {
  private: 'Ce workflow est privé.',
  people: 'Ce workflow est partagé avec des personnes désignées.',
  organization: "Ce workflow est partagé avec toute l'organisation, sauf les Invités.",
}

/** Even of a private workflow (spec 020, FR-14). */
export const ADMINISTRATORS_SEE =
  'Les administrateurs voient son nom, son type, son propriétaire, sa portée et sa date de création, jamais son contenu.'

/** Before an access is taken away: always the same words, for nothing tells who launched (FR-9). */
export const RUNS_MAY_STOP = "Des exécutions de ce workflow peuvent s'arrêter."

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
