import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { MY_SPENDING } from '../../test/fixtures'
import { MySpending } from './MySpending'

/** « Reste » → « 6,00 $ ». */
const amount = (term: string) =>
  screen.getByText(term).nextElementSibling?.textContent?.replace(/\s/g, ' ')

it('un workflow en attente : 1 $ dépensé, 3 $ mis de côté, et l’écran dit pourquoi (AC-12)', () => {
  const account = { ...MY_SPENDING, spent_usd: 1, reserved_usd: 3, remaining_usd: 6, limit_usd: 10 }
  render(
    <MySpending state={{ status: 'ready', value: account }} usesWorkflows onRetry={vi.fn()} />,
  )

  expect(amount('Dépensé')).toBe('1,00 $')
  expect(amount('Mis de côté')).toBe('3,00 $')
  expect(amount('Reste')).toBe('6,00 $')
  expect(
    screen.getByText(/Un workflow qui attend votre accord compte aussi dans ce qui est mis de côté/),
  ).toBeInTheDocument()
})
