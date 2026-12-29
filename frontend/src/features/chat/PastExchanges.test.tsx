import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'
import type { HistoryExchange } from '../../lib/api'
import { CITATION, MESSAGE } from '../../test/analysis'
import { CHARTED, CHARTED_BLOCKS, expectChart } from '../../test/answer'
import { PastExchanges } from './PastExchanges'

const shown: HistoryExchange = { position: 2, question: 'Visible', answer: {
  status: 'shown', text: 'R\u00e9ponse visible [1].', outcome: 'answered',
  citations: [CITATION], message_id: MESSAGE, blocks: [], limits: [],
} }
const hidden: HistoryExchange = { position: 1, question: 'Masqu\u00e9e', answer: { status: 'hidden' } }
const stopped: HistoryExchange = { position: 3, question: 'Arr\u00eat\u00e9e', answer: { status: 'stopped' } }
const none: HistoryExchange = { position: 4, question: 'Vide', answer: { status: 'none' } }

it('shows exchanges in order, sources and safe answer states', () => {
  render(<PastExchanges orgId="org" conversationId="conv" exchanges={[hidden, shown, stopped, none]}
    hasOlder={false} olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload={false} />)
  expect(screen.getAllByRole('heading', { level: 2 }).map((node) => node.textContent)).toEqual([
    'Masqu\u00e9e', 'Visible', 'Arr\u00eat\u00e9e', 'Vide',
  ])
  expect(screen.getByText(/R\u00e9ponse visible/)).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Sources \(1\)/ })).toBeInTheDocument()
  expect(screen.getByText(/Cette r\u00e9ponse n'est plus affich\u00e9e/).closest('[role="status"]')).not.toBeNull()
  expect(screen.getByText('R\u00e9ponse arr\u00eat\u00e9e.')).toBeInTheDocument()
  expect(screen.getByText('Aucun résultat')).toBeInTheDocument()
})

it('keeps focus when older exchanges are inserted', async () => {
  const user = userEvent.setup()
  const onOlder = vi.fn().mockResolvedValue(undefined)
  const props = { orgId: 'org', conversationId: 'conv', olderLoading: false, olderError: false,
    onOlder, canDownload: false }
  const { rerender } = render(<PastExchanges {...props} exchanges={[shown]} hasOlder />)
  const button = screen.getByRole('button', { name: 'Messages plus anciens' })
  button.focus()
  await user.keyboard('{Enter}')
  expect(onOlder).toHaveBeenCalledOnce()
  rerender(<PastExchanges {...props} exchanges={[hidden, shown]} hasOlder />)
  await waitFor(() => expect(button).toHaveFocus())
})

it('renders a verified chart from past answer blocks', async () => {
  const charted: HistoryExchange = { position: 6, question: 'Loyers', answer: {
    status: 'shown', text: CHARTED, outcome: 'answered', citations: [CITATION],
    message_id: MESSAGE, blocks: CHARTED_BLOCKS, limits: [],
  } }
  render(<PastExchanges orgId="org" conversationId="conv" exchanges={[charted]}
    hasOlder={false} olderLoading={false} olderError={false} onOlder={vi.fn()} canDownload={false} />)
  await expectChart(document.body)
})

it('opens on the last exchanges, then keeps the reading place when older ones come', async () => {
  const user = userEvent.setup()
  let height = 1000
  const measured = vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => height)
  const focus = vi.spyOn(HTMLElement.prototype, 'focus')
  const props = { orgId: 'org', conversationId: 'conv', olderLoading: false, olderError: false,
    onOlder: vi.fn().mockResolvedValue(undefined), canDownload: false, embedded: true }
  const inThread = (exchanges: HistoryExchange[]) =>
    <div data-conversation-thread data-testid="thread"><PastExchanges {...props} exchanges={exchanges} hasOlder /></div>
  const { rerender } = render(inThread([shown]))
  const thread = screen.getByTestId('thread')
  expect(thread.scrollTop).toBe(1000)
  thread.scrollTop = 40
  await user.click(screen.getByRole('button', { name: 'Messages plus anciens' }))
  height = 1600
  rerender(inThread([hidden, shown]))
  expect(thread.scrollTop).toBe(640)
  // The focus does not scroll the thread by itself.
  expect(focus).toHaveBeenLastCalledWith({ preventScroll: true })
  measured.mockRestore()
  focus.mockRestore()
})
