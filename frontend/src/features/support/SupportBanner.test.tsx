import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { formatDateTime } from '../../lib/format'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_ADMIN, AS_OWNER } from '../../test/fixtures'
import { SupportBanner } from './SupportBanner'

const PATH = '/api/organization/support'
const UNTIL = '2026-12-30T09:05:00Z'
const OPEN = json({ open: [{ id: 'req-1', expires_at: UNTIL }] })
const NONE = json({ open: [] })
const SENTENCE = `Accès de support ouvert jusqu'au ${formatDateTime(UNTIL)}`

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

it('an Admin sees the open access, without « Arrêter » (AC-6)', async () => {
  mockFetch({ [`GET ${PATH}`]: OPEN })
  render(<SupportBanner organization={AS_ADMIN} version={0} onStopped={vi.fn()} />)

  // The zone is there before its text, so that it is announced.
  expect(screen.getByRole('status')).toBeEmptyDOMElement()
  expect(await screen.findByText(SENTENCE)).toBeInTheDocument()
  expect(screen.queryByRole('button')).not.toBeInTheDocument()
})

it('an Owner stops it by the keyboard, and the end is announced (AC-6, AC-13)', async () => {
  const onStopped = vi.fn()
  mockFetch({
    [`GET ${PATH}`]: OPEN,
    'POST /api/organization/support/requests/req-1/stop': noContent(),
  })
  render(
    <>
      <SupportBanner organization={AS_OWNER} version={0} onStopped={onStopped} />
      <h1 tabIndex={-1}>Acme</h1>
    </>,
  )
  ;(await screen.findByRole('button', { name: "Arrêter l'accès de support" })).focus()
  await userEvent.keyboard('{Enter}')

  expect(await screen.findByText('Accès de support arrêté.')).toBeInTheDocument()
  expect(screen.getByRole('status')).not.toHaveTextContent(SENTENCE)
  expect(screen.getByRole('heading')).toHaveFocus()
  expect(onStopped).toHaveBeenCalledOnce()
})

it('is read again each minute, when the page comes back and after a decision; a failure keeps it', async () => {
  vi.useFakeTimers()
  const fetch = mockFetch({
    [`GET ${PATH}`]: [NONE, OPEN, apiError(500, 'internal_error'), NONE],
  })
  const reads = () => callsTo(fetch, `GET ${PATH}`).length
  const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  const { rerender } = render(
    <SupportBanner organization={AS_ADMIN} version={0} onStopped={vi.fn()} />,
  )
  await tick(0)
  expect(screen.queryByText(SENTENCE)).not.toBeInTheDocument()

  await tick(60_000)
  expect(screen.getByText(SENTENCE)).toBeInTheDocument()

  window.dispatchEvent(new Event('focus'))
  await tick(0)
  expect(reads()).toBe(3)
  expect(screen.getByText(SENTENCE)).toBeInTheDocument()

  rerender(<SupportBanner organization={AS_ADMIN} version={1} onStopped={vi.fn()} />)
  await tick(0)
  expect(screen.queryByText(SENTENCE)).not.toBeInTheDocument()
})
