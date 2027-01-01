/** Display of the regular tasks (spec 063); exhaustive over the closed words. */
import type { Cadence, PauseReason, RegularTask, Rhythm, Schedule } from './api'

export const CADENCE_LABELS: Readonly<Record<Cadence, string>> = {
  daily: 'Chaque jour',
  weekdays: 'Du lundi au vendredi',
  weekly: 'Chaque semaine',
  monthly: 'Chaque mois',
}

/** From 0, Monday, as the contract. */
export const WEEKDAYS = [
  'lundi',
  'mardi',
  'mercredi',
  'jeudi',
  'vendredi',
  'samedi',
  'dimanche',
] as const

export const PAUSE_SENTENCES: Readonly<Record<PauseReason, string>> = {
  person: 'En pause',
  unread: "En pause : ses 5 derniers résultats n'ont pas été ouverts",
  bases: "En pause : vous n'avez plus accès à ses bases",
  rights: 'En pause : vos droits ont changé',
  model: "En pause : son modèle n'est plus permis",
  changed: 'En pause : une base, un modèle ou un prix a changé. Refaites la demande',
}

/** « 8 h », « 8 h 30 ». */
function hourOf(minute: number): string {
  const rest = minute % 60
  return `${Math.floor(minute / 60)}\u00a0h${rest === 0 ? '' : `\u00a0${String(rest).padStart(2, '0')}`}`
}

/** « Chaque lundi à 8 h ». */
export function rhythmSentence({ cadence, weekday, month_day, at_minute }: Rhythm): string {
  const day =
    cadence === 'weekly' && weekday !== null
      ? `Chaque ${WEEKDAYS[weekday]}`
      : cadence === 'monthly' && month_day !== null
        ? `Le ${month_day === 1 ? '1er' : month_day} de chaque mois`
        : CADENCE_LABELS[cadence]
  return `${day} à ${hourOf(at_minute)}`
}

const NEXT = new Intl.DateTimeFormat('fr-FR', {
  weekday: 'long',
  day: 'numeric',
  month: 'long',
  hour: '2-digit',
  minute: '2-digit',
})

/** When it comes next, or why it does not. */
export function stateSentence({ status, reason, next_at }: RegularTask): string {
  if (status === 'paused') return PAUSE_SENTENCES[reason ?? 'person']
  return next_at === null ? '' : `Prochaine fois : ${NEXT.format(new Date(next_at))}`
}

/** In the time zone of this browser, where the person reads the hour. */
export function here(rhythm: Rhythm): Schedule {
  return { ...rhythm, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' }
}
