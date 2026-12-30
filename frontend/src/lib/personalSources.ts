import {
  CALENDAR_AUTHORIZE_URL,
  type CalendarPeriod,
  type EventTime,
  MAIL_AUTHORIZE_URL,
  type MailConnection,
  type PersonalSource,
  getCalendarConnection,
  getMailConnection,
  removeCalendarConnection,
  removeMailConnection,
  startCalendarAuthorization,
  startMailAuthorization,
} from './api'

/**
 * What Forge reads of a person's own source, with an authorization of its own: their mail (spec
 * 023) or their calendar (spec 029). The words, and the calls of the authorization.
 */
interface SourceWords {
  authorizeUrl: string
  read: () => Promise<MailConnection>
  start: () => Promise<void>
  remove: () => Promise<void>
  /** « Lecture de vos courriels ». */
  reading: string
  /** « vos courriels ». */
  mine: string
  authorize: string
  withdraw: string
  withdrawn: string
  dialog: string
  consequence: string
  unavailable: string
  about: string
  promise: string
  /** In the editor. */
  where: string
  atMost: string
  /** One, several, with a capital. */
  one: string
  many: string
  noneFound: string
  sources: string
  gone: string
}

export const PERSONAL_SOURCES: Readonly<Record<PersonalSource, SourceWords>> = {
  mail: {
    authorizeUrl: MAIL_AUTHORIZE_URL,
    read: getMailConnection,
    start: startMailAuthorization,
    remove: removeMailConnection,
    reading: 'Lecture de vos courriels',
    mine: 'vos courriels',
    authorize: 'Autoriser la lecture de mes courriels',
    withdraw: 'Retirer la lecture des courriels',
    withdrawn: 'L’autorisation de lecture des courriels est retirée.',
    dialog: 'Retirer l’autorisation de lecture des courriels',
    consequence:
      'Forge ne pourra plus lire vos courriels. Vos autres autorisations Google restent indépendantes.',
    unavailable: 'La lecture des courriels est indisponible.',
    about: 'la lecture de vos courriels',
    promise:
      "Forge lit uniquement les courriels que vous approuvez. Cette autorisation est personnelle et indépendante de Drive et de l'envoi.",
    where: 'Dans mes courriels',
    atMost: 'Nombre de courriels au plus',
    one: 'courriel',
    many: 'courriels',
    noneFound: 'Aucun courriel ne correspond',
    sources: 'Sources des courriels',
    gone: "Ce courriel n'est plus disponible.",
  },
  calendar: {
    authorizeUrl: CALENDAR_AUTHORIZE_URL,
    read: getCalendarConnection,
    start: startCalendarAuthorization,
    remove: removeCalendarConnection,
    reading: 'Lecture de votre agenda',
    mine: 'votre agenda',
    authorize: 'Autoriser la lecture de mon agenda',
    withdraw: "Retirer la lecture de l'agenda",
    withdrawn: "L'autorisation de lecture de l'agenda est retirée.",
    dialog: "Retirer l'autorisation de lecture de l'agenda",
    consequence:
      'Forge ne pourra plus lire votre agenda. Vos autres autorisations Google restent indépendantes.',
    unavailable: "La lecture de l'agenda est indisponible.",
    about: 'la lecture de votre agenda',
    promise:
      'Forge lit uniquement les événements que vous approuvez, dans votre agenda principal. Cette autorisation est personnelle et indépendante des autres.',
    where: 'Dans mon agenda',
    atMost: "Nombre d'événements au plus",
    one: 'événement',
    many: 'événements',
    noneFound: 'Aucun événement ne correspond',
    sources: 'Sources des événements',
    gone: "Cet événement n'est plus disponible.",
  },
}

export const CALENDAR_PERIODS: Readonly<Record<CalendarPeriod, string>> = {
  today_tomorrow: "Aujourd'hui et demain",
  next_7: 'Les 7 prochains jours',
  next_30: 'Les 30 prochains jours',
  last_7: 'Les 7 derniers jours',
  last_30: 'Les 30 derniers jours',
  last_90: 'Les 90 derniers jours',
}

/** « lundi 4 janvier 2027 »: a day of the calendar, never moved to the time zone of this browser. */
function day(date: string): string {
  const [year, month, number] = date.split('-').map(Number)
  return new Date(year, month - 1, number).toLocaleDateString('fr-FR', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  })
}

/** When an event is, as the person's calendar shows it. `end_date` is included. */
export function eventWhen({ start_date, start_time, end_date, end_time }: EventTime): string {
  const oneDay = start_date === end_date
  if (start_time === null || end_time === null) {
    return oneDay
      ? `${day(start_date)}, toute la journée`
      : `du ${day(start_date)} au ${day(end_date)}`
  }
  return oneDay
    ? `${day(start_date)}, de ${start_time} à ${end_time}`
    : `du ${day(start_date)} à ${start_time} au ${day(end_date)} à ${end_time}`
}
