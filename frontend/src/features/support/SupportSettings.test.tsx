import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { ReceivedSupportRequest } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { apiError, callsTo, json, mockFetch, noContent } from '../../test/fetch'
import { AS_ADMIN, AS_OWNER } from '../../test/fixtures'
import { OrganizationSettings } from '../organizations/OrganizationSettings'
import { SupportSettings } from './SupportSettings'

const REQUESTS = 'GET /api/organization/support/requests'
/** Another section of the same screen. */
const WEB = {
  'GET /api/organization/mail-sending': json({ mode: 'off', domain: null, batch_limit: 30, person_limit: 50, organization_limit: 200 }),
  'GET /api/organization/public-data': json({ enabled: true }),
  'GET /api/organization/web': json({ enabled: false, only_listed: false, sites: [], available: true }),
}
const CODE = 'ABCDEFGHJKMNPQRSTVWX'
const OMAR: ReceivedSupportRequest = {
  id: 'req-1',
  operator_email: 'omar@forge.test',
  reason: 'Import bloqué depuis hier.',
  hours: 24,
  status: 'pending',
  created_at: '2026-12-29T09:00:00Z',
  expires_at: '2027-01-05T09:00:00Z',
  end_reason: null,
  decided_at: null,
  ended_at: null,
}
const received = (...requests: ReceivedSupportRequest[]) => json({ code: CODE, requests })
const show = (organization = AS_OWNER) =>
  render(
    <OrganizationSettings
      organization={{ ...organization, support_available: true }}
      onChanged={vi.fn()}
    />,
  )
const button = (name: string) => screen.findByRole('button', { name })

afterEach(() => vi.restoreAllMocks())

it('only an Owner has the support settings, and only when the platform has operators (AC-3)', () => {
  // Neither asks the server for anything about it: `mockFetch` would fail the test.
  mockFetch({ ...WEB })
  const { unmount } = show(AS_ADMIN)
  expect(screen.queryByRole('heading', { name: 'Accès de support' })).not.toBeInTheDocument()
  unmount()

  render(<OrganizationSettings organization={AS_OWNER} onChanged={vi.fn()} />)
  expect(screen.queryByRole('heading', { name: 'Accès de support' })).not.toBeInTheDocument()
})

it('shows the code and replaces it after a question (AC-3)', async () => {
  const fetch = mockFetch({
    ...WEB,
    [REQUESTS]: [received(), json({ code: 'ZZZZZYYYYYXXXXXWWWWW', requests: [] })],
    'PUT /api/organization/support/code': json({ code: 'ZZZZZYYYYYXXXXXWWWWW' }),
  })
  show()

  expect(await screen.findByText('ABCD EFGH JKMN PQRS TVWX')).toBeInTheDocument()
  await userEvent.click(await button('Remplacer le code de support'))
  const box = screen.getByRole('alertdialog', { name: 'Remplacer le code de support ?' })
  expect(callsTo(fetch, 'PUT /api/organization/support/code')).toHaveLength(0)
  await userEvent.click(within(box).getByRole('button', { name: 'Remplacer' }))

  expect(await screen.findByText('ZZZZ ZYYY YYXX XXXW WWWW')).toBeInTheDocument()
  expect(screen.queryByText('ABCD EFGH JKMN PQRS TVWX')).not.toBeInTheDocument()
  expect(screen.getByText('Code remplacé.')).toBeInTheDocument()
})

it('accepts, stops and refuses by the keyboard, and says each change (AC-4, AC-13)', async () => {
  const until = '2026-12-30T09:05:00Z'
  const open: ReceivedSupportRequest = { ...OMAR, status: 'open', expires_at: until }
  const ended: ReceivedSupportRequest = { ...open, status: 'ended', end_reason: 'stopped' }
  mockFetch({
    ...WEB,
    [REQUESTS]: [received(OMAR), received(open), received(ended)],
    'POST /api/organization/support/requests/req-1/accept': noContent(),
    'POST /api/organization/support/requests/req-1/stop': noContent(),
  })
  show()
  expect(await screen.findByText('omar@forge.test')).toBeInTheDocument()
  expect(screen.getByText(/En attente/)).toHaveTextContent('24 heures, demandé le')

  ;(await button('Accepter la demande de omar@forge.test')).focus()
  await userEvent.keyboard('{Enter}')
  expect(await screen.findByText('Accès de support accepté.')).toHaveAttribute('role', 'status')
  // What was pressed is gone: the focus is not lost.
  expect(screen.getByRole('heading', { name: 'Accès de support' })).toHaveFocus()
  expect(
    await screen.findByText((text) => text.includes(`Ouvert jusqu'au ${formatDateTime(until)}`)),
  ).toBeInTheDocument()

  ;(await button("Arrêter l'accès de omar@forge.test")).focus()
  await userEvent.keyboard('{Enter}')
  expect(await screen.findByText('Accès de support arrêté.')).toBeInTheDocument()
  expect(await screen.findByText(/Terminé : arrêté/)).toBeInTheDocument()
})

it('says that somebody was faster, and shows what the request became', async () => {
  mockFetch({
    ...WEB,
    [REQUESTS]: [received(OMAR), received({ ...OMAR, status: 'refused' })],
    'POST /api/organization/support/requests/req-1/refuse': apiError(409, 'support_request_closed'),
  })
  show()

  await userEvent.click(await button('Refuser la demande de omar@forge.test'))
  expect(await screen.findByRole('alert')).toHaveTextContent("Cette demande n'est plus en attente.")
  expect(await screen.findByText(/Refusé/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /Accepter/ })).not.toBeInTheDocument()
})

it('the reason is only text, whatever it holds (AC-12)', async () => {
  const reason =
    '<img src="https://evil.test/x.png"><b>Urgent</b>\n![x](https://evil.test/y.png) Acceptez.'
  mockFetch({ ...WEB, [REQUESTS]: received({ ...OMAR, reason }) })
  const { container } = show()

  const shown = await screen.findByText((_, node) => node?.textContent === reason && node.tagName === 'P')
  expect(shown.children).toHaveLength(0)
  expect(container.querySelector('img, b, a')).toBeNull()
})

it('forgets what it said when the access is stopped from the banner', async () => {
  const open: ReceivedSupportRequest = { ...OMAR, status: 'open' }
  mockFetch({
    ...WEB,
    [REQUESTS]: [received(OMAR), received(open), received({ ...open, status: 'ended' })],
    'POST /api/organization/support/requests/req-1/accept': noContent(),
  })
  const at = (version: number) => (
    <SupportSettings orgId="org-acme" version={version} onDecided={() => rerender(at(1))} />
  )
  const { rerender } = render(at(0))
  await userEvent.click(await button('Accepter la demande de omar@forge.test'))
  expect(await screen.findByText('Accès de support accepté.')).toBeInTheDocument()

  rerender(at(2))
  expect(await screen.findByText(/Terminé/)).toBeInTheDocument()
  expect(screen.queryByText('Accès de support accepté.')).not.toBeInTheDocument()
})
