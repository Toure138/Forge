import {
  type ApprovalEmail,
  type ApprovalEvent,
  CALENDAR_AUTHORIZE_URL,
  type CalendarPeriod,
  type EmailPassage,
  type EventPassage,
  type EventTime,
  MAIL_AUTHORIZE_URL,
  MAIL_SENDING_AUTHORIZE_URL,
  type MailConnection,
  type OutsideItem,
  type PersonalSource,
  getCalendarConnection,
  getMailConnection,
  getMailSendingConnection,
  removeCalendarConnection,
  removeMailConnection,
  removeMailSendingConnection,
  startCalendarAuthorization,
  startMailAuthorization,
  startMailSendingAuthorization,
} from './api'

/** What a person authorizes apart: to read a source of theirs, or to send from their Gmail. */
export type PersonalAuthorization = PersonalSource | 'mail_sending'

/** The words and the calls of an authorization. */
interface AuthorizationWords {
  authorizeUrl: string
  read: () => Promise<MailConnection>
  start: () => Promise<void>
  remove: () => Promise<void>
  /** « Lecture de vos courriels ». */
  reading: string
  /** Before the status. */
  what: string
  authorize: string
  withdraw: string
  withdrawn: string
  dialog: string
  consequence: string
  unavailable: string
  about: string
  promise: string
}

/**
 * What Forge reads of a person's own source, with an authorization of its own: their mail (spec
 * 023) or their calendar (spec 029).
 */
interface SourceWords extends AuthorizationWords {
  /** « vos courriels ». */
  mine: string
  /** In the editor. */
  where: string
  atMost: string
  /** One, several, with a capital. */
  one: string
  many: string
  /** Of a list to approve. */
  approve: string
  found: string
  keepOne: string
  kept: string
  /** Of a source whose subject or title is not known yet. */
  unnamed: string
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
    what: 'Lecture',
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
    approve: 'Courriels à approuver',
    found: 'Courriels trouvés',
    keepOne: 'Gardez au moins un courriel, ou refusez.',
    kept: 'courriels gardés.',
    unnamed: 'Un courriel',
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
    what: 'Lecture',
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
    approve: 'Événements à approuver',
    found: 'Événements trouvés',
    keepOne: 'Gardez au moins un événement, ou refusez.',
    kept: 'événements gardés.',
    unnamed: 'Un événement',
    noneFound: 'Aucun événement ne correspond',
    sources: 'Sources des événements',
    gone: "Cet événement n'est plus disponible.",
  },
}

export const AUTHORIZATIONS: Readonly<Record<PersonalAuthorization, AuthorizationWords>> = {
  ...PERSONAL_SOURCES,
  mail_sending: {
    authorizeUrl: MAIL_SENDING_AUTHORIZE_URL,
    read: getMailSendingConnection,
    start: startMailSendingAuthorization,
    remove: removeMailSendingConnection,
    reading: 'Envoi de courriels',
    what: 'Envoi',
    authorize: "Autoriser l'envoi depuis mon Gmail",
    withdraw: "Retirer l'envoi de courriels",
    withdrawn: "L'autorisation d'envoi de courriels est retirée.",
    dialog: "Retirer l'autorisation d'envoi de courriels",
    consequence:
      'Forge ne pourra plus envoyer de courriels depuis votre Gmail. Vos autres autorisations Google restent indépendantes.',
    unavailable: "L'envoi de courriels est indisponible.",
    about: "l'envoi depuis votre Gmail",
    promise:
      "Forge envoie seulement les messages que vous confirmez, après les avoir affichés. Cette autorisation ne permet pas de lire vos courriels, et elle est indépendante des autres.",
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

/** A line of a list to approve. */
export interface PersonalLine {
  id: string
  /** Ticked until the person says otherwise; never a private event (spec 029, FR-9). */
  proposed: boolean
  title: string
  from?: string
  when: string
}

const NO_SUBJECT = '(sans objet)'
const sentAt = (date: string) => new Date(date).toLocaleString('fr-FR')

export function emailLines(emails: readonly ApprovalEmail[]): PersonalLine[] {
  return emails.map((email) => ({
    id: email.email_id,
    proposed: true,
    title: email.subject || NO_SUBJECT,
    from: email.sender,
    when: sentAt(email.date),
  }))
}

export function eventLines(events: readonly ApprovalEvent[]): PersonalLine[] {
  return events.map((event) => ({
    id: event.event_id,
    proposed: !event.private,
    title: event.title,
    when: eventWhen(event),
  }))
}

/** What a source of a Mission is, in words: what was read again wins over what came with it. */
export function personalTitle(
  { source, email, event }: OutsideItem,
  found?: EmailPassage | EventPassage | null,
): { title: string; detail: string } {
  const known = found ?? email ?? event
  if (known === null) return { title: PERSONAL_SOURCES[source].unnamed, detail: '' }
  return 'subject' in known
    ? { title: known.subject || NO_SUBJECT, detail: `${known.sender}, ${sentAt(known.date)}` }
    : { title: known.title, detail: eventWhen(known) }
}
