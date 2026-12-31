import type { HistoryEntry } from '../../lib/api'

export interface Period {
  label: string
  entries: HistoryEntry[]
}

const DAY_MS = 24 * 60 * 60 * 1000
const month = new Intl.DateTimeFormat('fr-FR', { month: 'long', year: 'numeric' })

/** Days between two dates of the calendar of the computer, whatever the time and the clock change. */
function daysBetween(from: Date, to: Date): number {
  const day = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate())
  return Math.round((day(to) - day(from)) / DAY_MS)
}

function periodOf(date: Date, now: Date): string {
  const days = daysBetween(date, now)
  if (days <= 0) return "Aujourd'hui"
  if (days === 1) return 'Hier'
  if (days <= 7) return '7 derniers jours'
  if (days <= 30) return '30 derniers jours'
  const name = month.format(date)
  return name.charAt(0).toUpperCase() + name.slice(1)
}

/** The conversations by period (spec 046, FR-5), in the order the server gave them. */
export function byPeriod(entries: readonly HistoryEntry[], now: Date): Period[] {
  const periods: Period[] = []
  for (const entry of entries) {
    const label = periodOf(new Date(entry.last_message_at), now)
    const last = periods.at(-1)
    if (last?.label === label) last.entries.push(entry)
    else periods.push({ label, entries: [entry] })
  }
  return periods
}
