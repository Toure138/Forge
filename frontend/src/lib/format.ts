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
