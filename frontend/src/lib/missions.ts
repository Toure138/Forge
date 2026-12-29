/** Display labels of the Missions (spec 033). Why no plan could be proposed is in `errors.ts`. */
import type { MissionCapability, MissionTaskState, MissionView } from './api'

export const CAPABILITY_LABELS: Readonly<Record<MissionCapability, string>> = {
  search: 'Chercher',
  read: 'Lire',
  write: 'Rédiger',
}

export const TASK_STATE_LABELS: Readonly<Record<MissionTaskState, string>> = {
  waiting: 'en attente',
  running: 'en cours',
  done: 'finie',
  failed: 'échouée',
  skipped: 'non faite',
}
const MANY_STATES: Readonly<Record<MissionTaskState, string>> = {
  waiting: 'en attente',
  running: 'en cours',
  done: 'finies',
  failed: 'échouées',
  skipped: 'non faites',
}

/** « 3 finies, 1 échouée » */
export function countTasks(states: readonly MissionTaskState[]): string {
  return (['done', 'running', 'waiting', 'failed', 'skipped'] as const)
    .flatMap((state) => {
      const count = states.filter((one) => one === state).length
      return count === 0 ? [] : `${count} ${(count > 1 ? MANY_STATES : TASK_STATE_LABELS)[state]}`
    })
    .join(', ')
}

/** Spec 033, FR-10. */
export const SIMPLE_REQUEST =
  "C'est une question simple : l'agent Documents y répond sans plan à approuver."

/** What came of a message of a past conversation, when it gave no result. */
export const PAST_MISSION: Readonly<
  Record<Exclude<MissionView['status'], 'completed' | 'impossible'>, string>
> = {
  asking: 'Forge a besoin de précisions.',
  pending: 'Plan en attente de votre accord.',
  simple: SIMPLE_REQUEST,
  refused: 'Plan refusé.',
  abandoned: "Ce plan n'a pas été approuvé.",
  running: 'Mission en cours.',
  interrupted: 'Mission arrêtée avant la fin.',
  failed: "La mission s'est arrêtée sur une erreur.",
}

/** Whether the person may still answer, approve or correct it. */
export function isWaiting({ status }: Pick<MissionView, 'status'>): boolean {
  return status === 'asking' || status === 'pending'
}
