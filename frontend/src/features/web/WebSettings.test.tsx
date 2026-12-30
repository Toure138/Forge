import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { WebSettings as Settings } from '../../lib/api'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { WebSettings } from './WebSettings'

const READ = 'GET /api/organization/web'
const SAVE = 'PUT /api/organization/web'
const OFF: Settings = { enabled: false, only_listed: false, sites: [], available: true }
const ON: Settings = { ...OFF, enabled: true, sites: ['rumeurs.example'] }

afterEach(() => vi.restoreAllMocks())

it('coupé au départ ; permis, puis un site interdit, au clavier (AC-10)', async () => {
  const user = userEvent.setup()
  const spy = mockFetch({
    [READ]: json(OFF),
    [SAVE]: [json({ ...OFF, enabled: true }), json(ON), apiError(403, 'permission_denied')],
  })
  render(<WebSettings orgId="org-acme" />)
  const allow = await screen.findByRole('checkbox', { name: 'Permettre de chercher sur le web' })
  expect(allow).not.toBeChecked()
  expect(screen.queryByLabelText('Interdire un site')).toBeNull()

  allow.focus()
  await user.keyboard(' ')
  await user.type(await screen.findByLabelText('Interdire un site'), 'https://rumeurs.example/a{Enter}')
  expect(callsTo(spy, SAVE).map(({ body }) => body)).toEqual([
    { enabled: true, only_listed: false, sites: [] },
    { enabled: true, only_listed: false, sites: ['https://rumeurs.example/a'] },
  ])
  // The site that the server understood.
  expect(await screen.findByRole('list', { name: 'Sites interdits' })).toHaveTextContent(
    'rumeurs.example',
  )
  expect(screen.getByLabelText('Interdire un site')).toHaveFocus()

  // Refused: what is shown stays what the server has.
  await user.click(allow)
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(allow).toBeChecked()
})

it('un site interdit ne devient jamais permis ; revenir en arrière rend la liste', async () => {
  const user = userEvent.setup()
  const spy = mockFetch({
    [READ]: json(ON),
    [SAVE]: [json({ ...ON, only_listed: true, sites: [] }), json(ON)],
  })
  render(<WebSettings orgId="org-acme" />)
  await user.click(await screen.findByLabelText('Seulement les sites permis'))
  expect(await screen.findByLabelText('Autoriser un site')).toBeInTheDocument()
  expect(screen.getByText(/Aucun site permis/)).toBeInTheDocument()
  expect(screen.queryByText('rumeurs.example')).toBeNull()

  await user.click(screen.getByLabelText('Tous, sauf les sites interdits'))
  await waitFor(() => expect(screen.getByText('rumeurs.example')).toBeInTheDocument())
  expect(callsTo(spy, SAVE).map(({ body }) => body)).toEqual([
    { enabled: true, only_listed: true, sites: [] },
    { enabled: true, only_listed: false, sites: ['rumeurs.example'] },
  ])
})

it('sans moteur, le web est « non disponible » (AC-11)', async () => {
  mockFetch({ [READ]: json({ ...OFF, available: false }) })
  render(<WebSettings orgId="org-acme" />)
  expect(await screen.findByText(/^Non disponible/)).toBeInTheDocument()
})
