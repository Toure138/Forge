import { expect, it } from 'vitest'
import type { HistoryEntry } from '../../lib/api'
import { byPeriod } from './periods'

const at = (id: string, date: Date): HistoryEntry => ({
  id,
  title: id,
  agent: { kind: 'assistant', name: null },
  last_message_at: date.toISOString(),
})

it('range par jour du calendrier, pas par tranche de 24 heures', () => {
  const now = new Date(2026, 11, 31, 0, 10)
  const groups = byPeriod(
    [
      at('a', new Date(2026, 11, 31, 0, 1)),
      at('b', new Date(2026, 11, 30, 23, 59)),
      at('c', new Date(2026, 11, 24, 8)),
      at('d', new Date(2026, 11, 1, 8)),
      at('e', new Date(2026, 10, 30, 8)),
      at('f', new Date(2026, 10, 2, 8)),
    ],
    now,
  )
  expect(groups.map(({ label, entries }) => [label, entries.map((e) => e.id).join('')])).toEqual([
    ["Aujourd'hui", 'a'],
    ['Hier', 'b'],
    ['7 derniers jours', 'c'],
    ['30 derniers jours', 'd'],
    ['Novembre 2026', 'ef'],
  ])
})
