import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { SupportRequest, SupportSheet } from '../../lib/api'
import { apiError, calls, callsTo, json, mockFetch } from '../../test/fetch'
import { SupportPanel } from './SupportPanel'

const MINE = 'GET /api/support/requests'
const SHEET = 'GET /api/support/requests/req-1/sheet'
const OPEN: SupportRequest = {
  id: 'req-1',
  reason: 'Import bloqué depuis hier.',
  hours: 24,
  status: 'open',
  created_at: '2026-12-29T09:00:00Z',
  expires_at: '2026-12-30T09:05:00Z',
  end_reason: null,
}
const sheet = (value: SupportSheet) => json(value)
const openSheet = async () =>
  userEvent.click(await screen.findByRole('button', { name: /^Ouvrir la fiche/ }))
const part = (name: string) => userEvent.click(screen.getByRole('button', { name }))
const content = () => screen.getByRole('region', { name: 'Contenu de la fiche' })

afterEach(() => vi.restoreAllMocks())

it('asks by the keyboard; the answer does not say whether the code exists (AC-2, AC-13)', async () => {
  const fetch = mockFetch({
    [MINE]: [json([]), json([{ ...OPEN, status: 'pending' }])],
    'POST /api/support/requests': json(null, 202),
  })
  render(<SupportPanel onClose={vi.fn()} />)
  expect(await screen.findByText('Aucune demande')).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Support' })).toHaveFocus()

  await userEvent.type(screen.getByLabelText('Code de support'), 'abcde fghjk')
  await userEvent.type(screen.getByLabelText('Motif'), 'Trop court{Tab}')
  await userEvent.keyboard('{ArrowUp}')
  expect(screen.getByRole('radio', { name: '1 heure' })).toBeChecked()
  await userEvent.type(screen.getByLabelText('Motif'), ', ou presque.')
  screen.getByRole('button', { name: 'Demander' }).focus()
  await userEvent.keyboard('{Enter}')

  expect(await screen.findByText('Demande envoyée si ce code est valide.')).toHaveAttribute(
    'role',
    'status',
  )
  expect(callsTo(fetch, 'POST /api/support/requests')[0].body).toEqual({
    code: 'abcde fghjk',
    reason: 'Trop court, ou presque.',
    hours: 1,
  })
  expect(await screen.findByText(/En attente/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /fiche/ })).not.toBeInTheDocument()
})

it('refuses a short reason by itself, and says the refusals of the server (AC-2)', async () => {
  const fetch = mockFetch({
    [MINE]: json([]),
    'POST /api/support/requests': apiError(429, 'too_many_support_requests'),
  })
  render(<SupportPanel onClose={vi.fn()} />)
  await userEvent.type(screen.getByLabelText('Code de support'), 'abcde')
  await userEvent.type(screen.getByLabelText('Motif'), 'Court')
  await userEvent.click(screen.getByRole('button', { name: 'Demander' }))
  expect(screen.getByRole('alert')).toHaveTextContent("Donnez un motif d'au moins 10 caractères.")
  expect(callsTo(fetch, 'POST /api/support/requests')).toHaveLength(0)

  await userEvent.type(screen.getByLabelText('Motif'), ' mais complété')
  await userEvent.click(screen.getByRole('button', { name: 'Demander' }))
  expect(await screen.findByText(/dix demandes en une heure/)).toBeInTheDocument()
  // What was typed is not lost.
  expect(screen.getByLabelText('Code de support')).toHaveValue('abcde')
})

it('reads a part only when it is asked, and shows reasons and numbers in words (AC-7)', async () => {
  const fetch = mockFetch({
    [MINE]: json([OPEN]),
    [`${SHEET}/documents`]: sheet({
      part: 'documents',
      bases: [{ number: 1, statuses: { indexed: 12, error: 3 }, reasons: { password_protected: 3 } }],
    }),
    [`${SHEET}/drive`]: sheet({
      part: 'drive',
      folders: [{ number: 1, state: 'suspended', last_success_at: null, reason: 'unknown_yet' }],
    }),
    [`${SHEET}/errors`]: sheet({
      part: 'errors',
      errors: [
        {
          occurred_at: '2026-12-28T10:00:00Z',
          agent: 'rag',
          model_id: 'claude-opus-5-5',
          reason: 'unavailable',
        },
      ],
    }),
    [`${SHEET}/spending`]: sheet({ part: 'spending', month: '2026-12-01', used_micros: 12_340_000 }),
  })
  render(<SupportPanel onClose={vi.fn()} />)
  await openSheet()
  expect(calls(fetch).filter((call) => call.path.includes('/sheet/'))).toHaveLength(0)

  await part('Documents')
  expect(await within(content()).findByText('Base 1')).toBeInTheDocument()
  for (const line of ['Indexé : 12', 'En erreur : 3', 'Fichier protégé par mot de passe : 3']) {
    expect(within(content()).getByText(line)).toBeInTheDocument()
  }

  await part('Drive')
  expect(await within(content()).findByText('Dossier 1')).toBeInTheDocument()
  expect(content()).toHaveTextContent('Suspendu')
  expect(content()).toHaveTextContent('unknown_yet')
  expect(content()).toHaveTextContent('Jamais synchronisé')

  await part('Erreurs')
  expect(await within(content()).findByText(/Documents, claude-opus-5-5/)).toBeInTheDocument()

  await part('Dépense')
  expect(await within(content()).findByText(/12,34/)).toBeInTheDocument()
})

it('says that the access is over, and shows nothing more of the organization (AC-6)', async () => {
  mockFetch({
    [MINE]: [json([OPEN]), json([{ ...OPEN, status: 'ended', end_reason: 'stopped' }])],
    [`${SHEET}/organization`]: [
      sheet({
        part: 'organization',
        name: 'Acme',
        created_at: '2026-11-01T09:00:00Z',
        members: { owner: 2, admin: 1 },
      }),
      apiError(410, 'support_access_ended'),
    ],
  })
  render(<SupportPanel onClose={vi.fn()} />)
  await openSheet()
  await part('Organisation')
  expect(await within(content()).findByText('Acme')).toBeInTheDocument()

  await part('Organisation')
  expect(await screen.findByText('Cet accès est terminé.')).toBeInTheDocument()
  expect(screen.queryByText('Acme')).not.toBeInTheDocument()
  expect(await screen.findByText(/Terminé : arrêté/)).toBeInTheDocument()
})

it('Escape closes it, and Tab stays inside (AC-13)', async () => {
  mockFetch({ [MINE]: json([]) })
  const onClose = vi.fn()
  render(<SupportPanel onClose={onClose} />)
  await screen.findByText('Aucune demande')

  await userEvent.tab({ shift: true })
  expect(screen.getByRole('button', { name: 'Actualiser' })).toHaveFocus()
  await userEvent.tab()
  expect(screen.getByRole('button', { name: 'Fermer' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  expect(onClose).toHaveBeenCalledOnce()
})
