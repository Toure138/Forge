/** Dates of the API (ISO 8601 strings) shown in French. */

const DATE_TIME = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
const DATE = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'long' })

const TIME = new Intl.DateTimeFormat('fr-FR', { timeStyle: 'short' })

/** « 14:05 ». */
export function formatTime(iso: string): string {
  return TIME.format(new Date(iso))
}

export function formatDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso))
}

/** After « jusqu'à »: « 17 h 05 » today, « demain 9 h 12 », else the whole date. */
export function formatDeadline(iso: string, now: Date = new Date()): string {
  const date = new Date(iso)
  const time = `${date.getHours()}\u00a0h\u00a0${String(date.getMinutes()).padStart(2, '0')}`
  if (date.toDateString() === now.toDateString()) return time
  const tomorrow = new Date(now)
  tomorrow.setDate(now.getDate() + 1)
  return date.toDateString() === tomorrow.toDateString() ? `demain ${time}` : formatDateTime(iso)
}

export function formatDate(iso: string): string {
  return DATE.format(new Date(iso))
}

const CALENDAR_DATE = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'long', timeZone: 'UTC' })

/** A date without time (`YYYY-MM-DD`): the same day in every time zone. */
export function formatCalendarDate(date: string): string {
  return CALENDAR_DATE.format(new Date(`${date}T00:00:00Z`))
}

const MONTH = new Intl.DateTimeFormat('fr-FR', { month: 'long', timeZone: 'UTC' })
const MONTH_YEAR = new Intl.DateTimeFormat('fr-FR', {
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
})

/** « 1er février »: the day a monthly limit starts again (`YYYY-MM-DD`, always a first day). */
export function formatRenewal(date: string): string {
  return `1er ${MONTH.format(new Date(`${date}T00:00:00Z`))}`
}

/** « Décembre 2026 », from its first day (`YYYY-MM-DD`). */
export function formatMonth(date: string): string {
  const month = MONTH_YEAR.format(new Date(`${date}T00:00:00Z`))
  return month.charAt(0).toUpperCase() + month.slice(1)
}

const COUNT = new Intl.NumberFormat('fr-FR')

/** The length of a text and its maximum: « 10 sur 4 000 », with plain spaces. */
export function formatCounter(length: number, max: number): string {
  return `${COUNT.format(length)} sur ${COUNT.format(max)}`.replace(/\s/g, ' ')
}

const NUMBER = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const BYTE_UNITS = ['o', 'Ko', 'Mo', 'Go', 'To'] as const

/** A size in bytes, in binary units with French symbols: « 512 o », « 2,3 Mo », « 10 Go ». */
export function formatBytes(bytes: number): string {
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < BYTE_UNITS.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${NUMBER.format(value)} ${BYTE_UNITS[unit]}`
}

/** « 4 documents lus sur 12 » */
export function readCount(done: number, total: number): string {
  return `${done} ${done > 1 ? 'documents lus' : 'document lu'} sur ${total}`
}
