import { within } from '@testing-library/react'
import { expect } from 'vitest'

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
