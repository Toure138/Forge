import { within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect } from 'vitest'
import type { AnswerBlock } from '../lib/api'

/** Markdown where only plain text is expected: a question, a passage, a name (spec 025, AC-1). */
export const RAW = '**Nord** ~~Sud~~ `x` [site](https://attaquant.example) [1]'
/** `RAW`, as `userEvent.type` wants it. */
export const RAW_TYPED = RAW.replaceAll('[', '[[')

/** An answer with a title, a link, a source, a code and a table. */
export const FORMED =
  '## Délais\n\nVoir [le guide](https://guide.example/) [1].\n\n```sql\nSELECT 1;\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |'

/** The one display of an answer, whatever the screen (AC-1). */
export function expectFormed(screen: HTMLElement) {
  const zone = within(screen)
  expect(zone.getByRole('heading', { name: 'Délais' })).toBeInTheDocument()
  expect(zone.getByRole('button', { name: 'le guide' })).toBeInTheDocument()
  expect(zone.getByRole('button', { name: 'Ouvrir la source 1' })).toBeInTheDocument()
  expect(zone.getByRole('button', { name: 'Copier le code SQL' })).toBeInTheDocument()
  expect(zone.getByRole('button', { name: 'Exporter le tableau 1 en CSV' })).toBeInTheDocument()
  expect(screen.querySelector('a, img, script')).toBeNull()
}

/** `FIVE_SOURCES` under an answer, whatever the screen: their list is closed (spec 026, AC-1). */
export function expectClosedSources(screen: HTMLElement) {
  const button = within(screen).getByRole('button', { name: 'Sources (5)' })
  expect(button).toHaveAttribute('aria-expanded', 'false')
  expect(within(screen).queryByRole('region', { name: /^Source/ })).not.toBeInTheDocument()
  expect(screen.querySelector('[data-source]')).toBeNull()
}

/** A table that the server has found in source 1, and what it gives to draw it (spec 027). */
export const CHARTED = '| Bail | Loyer |\n|---|---|\n| Nord | 1 200 € [1] |\n| Sud | 950 € [1] |'
export const CHARTED_BLOCKS: AnswerBlock[] = [
  {
    version: 1,
    id: 'table-1',
    kind: 'chart',
    state: 'ready',
    origin: 'sources',
    line: 1,
    rows: 2,
    columns: 2,
    charts: [
      {
        views: ['bars'],
        columns: [
          {
            column: 1,
            sources: [1],
            cells: [
              { row: 0, text: '1 200 €', value: '1200' },
              { row: 1, text: '950 €', value: '950' },
            ],
          },
        ],
      },
    ],
    days: null,
    left_out: [],
    not_found: [],
    too_large: false,
  },
]

/** The table of `CHARTED` first, then its chart, whatever the screen (spec 027, AC-1). */
export async function expectChart(screen: HTMLElement) {
  const zone = within(screen)
  const view = await zone.findByRole('button', { name: /^Voir en graphique/ })
  expect(zone.getByRole('table')).toBeInTheDocument()
  await userEvent.click(view)
  expect(await zone.findByRole('figure', { name: 'Loyer par Bail' })).toHaveTextContent('1 200 €')
}
