import type { RegularTask, Rhythm } from '../lib/api'
import { THREAD } from './analysis'

/** The regular tasks of the tests (spec 063). */
export const LIST = 'GET /api/regular-tasks'
export const MONDAY: Rhythm = { cadence: 'weekly', weekday: 0, month_day: null, at_minute: 480 }
export const REGULAR: RegularTask = {
  id: '99999999-9999-4999-8999-999999999999',
  request: 'Chaque lundi, fais-moi le point des ventes',
  schedule: { ...MONDAY, timezone: 'Europe/Paris' },
  status: 'active',
  reason: null,
  next_at: '2027-01-04T07:00:00Z',
  last_at: null,
  conversation_id: THREAD,
  max_cost_usd: 1.25,
}
