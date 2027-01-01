/** Display labels of the Missions (specs 033, 034). Why no plan could be proposed: `errors.ts`. */
import type {
  ExpectedItem,
  MissionCapability,
  MissionCause,
  MissionEnding,
  MissionRevision,
  MissionTask,
  MissionTaskState,
  MissionView,
  ServiceReason,
} from './api'

export const CAPABILITY_LABELS: Readonly<Record<MissionCapability, string>> = {
  search: 'Chercher',
  read: 'Lire',
  table: 'Lire un tableau',
  calculate: 'Calculer',
  write: 'Rédiger',
  web_search: 'Chercher sur le web',
  web_read: 'Lire des pages web',
  mail: 'Lire mes courriels',
  calendar: 'Lire mon agenda',
  tool: 'Utiliser un outil externe',
}

export const TASK_STATE_LABELS: Readonly<Record<MissionTaskState, string>> = {
  waiting: 'en attente',
  running: 'en cours',
  done: 'finie',
  failed: 'échouée',
  skipped: 'non faite',
  avoided: 'pas nécessaire',
}
const MANY_STATES: Readonly<Record<MissionTaskState, string>> = {
  waiting: 'en attente',
  running: 'en cours',
  done: 'finies',
  failed: 'échouées',
  skipped: 'non faites',
  avoided: 'pas nécessaires',
}

/** « 3 finies, 1 échouée » */
export function countTasks(states: readonly MissionTaskState[]): string {
  return (['done', 'running', 'waiting', 'failed', 'skipped', 'avoided'] as const)
    .flatMap((state) => {
      const count = states.filter((one) => one === state).length
      return count === 0 ? [] : `${count} ${(count > 1 ? MANY_STATES : TASK_STATE_LABELS)[state]}`
    })
    .join(', ')
}

/** Spec 060: what a request for an assistant is told. */
export const MAKES_ASSISTANT = 'Un assistant se crée avec Forge, en quelques questions.'
export const CANNOT_MAKE_ASSISTANT = "Vous n'avez pas la permission de créer un assistant."

/** Spec 033, FR-10. */
export const SIMPLE_REQUEST =
  "C'est une question simple : l'assistant Documents y répond sans plan à approuver."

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

/** Spec 034 (FR-10): how a result ended. */
export const ENDING_TITLES: Readonly<Record<MissionEnding, string>> = {
  complete: 'Résultat complet',
  incomplete: 'Résultat incomplet',
  failed: 'Résultat sans réponse',
}

/** A right that was lost says « non trouvé », like what is not there: nothing tells them apart. */
export const CAUSE_LABELS: Readonly<Record<MissionCause, string>> = {
  not_found: 'non trouvé',
  no_source: 'affirmé sans source',
  wrong_number: 'un nombre ne correspond pas à sa source',
  form: 'pas dans la forme demandée',
  not_read: "un document n'a pas pu être lu",
  task_failed: 'une tâche a échoué',
  limit: 'une limite a été atteinte',
  language: 'pas dans la langue demandée',
  doubt: 'à vérifier',
  table_too_large: 'un tableau est trop grand',
  no_table: 'aucun tableau lisible',
  not_calculable: "le calcul n'a pas pu être fait",
  no_web: "rien n'a pu être lu sur le web",
  no_service: 'un service refusé ou indisponible',
}

/** Spec 044 (FR-2): never what an administrator set, only what I may do about it. */
export const CLOSED_LABELS: Readonly<Record<ServiceReason, string>> = {
  mail_disabled: 'La lecture des courriels est coupée dans votre organisation.',
  mail_not_authorized: "La lecture de vos courriels n'est pas autorisée.",
  calendar_disabled: "La lecture de l'agenda est coupée dans votre organisation.",
  calendar_not_authorized: "La lecture de votre agenda n'est pas autorisée.",
  tools_unavailable: 'Les outils externes sont indisponibles.',
  mail_sending_disabled: "L'envoi de courriels est coupé dans votre organisation.",
  services_confidential: 'Une source confidentielle ne permet pas ces services.',
}

const FORMS: Readonly<Record<ExpectedItem['form'], string>> = {
  text: '',
  table: ' (tableau)',
  list: ' (liste)',
}

export function expectedItemLabel({ text, form }: ExpectedItem): string {
  return `${text}${FORMS[form]}`
}

/** The tasks of the revisions, after those of the plan: only what they do is known (FR-15). */
export function allTasks(
  plan: readonly MissionTask[],
  revisions: readonly MissionRevision[],
): MissionTask[] {
  const added = revisions.flatMap((revision) => revision.added)
  return [
    ...plan,
    ...added.map((capability): MissionTask => ({
      name: 'Tâche ajoutée',
      capability,
      instructions: '',
      expected: '',
      after: [],
      knowledge_bases: [],
      model: null,
      redone: false,
      max_documents: null,
      recent_days: null,
      addresses: [],
      words: null,
      period: null,
      tool: null,
      state: 'waiting',
    })),
  ]
}

/** « Plan revu : Les préavis (non trouvé). Ajouté : Chercher, Rédiger. » */
export function revisionSentence(
  { items, causes, added }: MissionRevision,
  expected: readonly ExpectedItem[],
): string {
  const missing = items.flatMap((item) => expected[item]?.text ?? []).join(', ')
  const why = causes.map((cause) => CAUSE_LABELS[cause]).join(', ')
  const what = added.map((capability) => CAPABILITY_LABELS[capability]).join(', ')
  return `Plan revu : ${missing === '' ? why : `${missing} (${why})`}. Ajouté : ${what}.`
}
