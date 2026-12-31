import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import type { ActiveOrganization } from '../../lib/api'
import { apiError, calls, callsTo, json, mockFetch } from '../../test/fetch'
import { OrganizationSettings } from '../organizations/OrganizationSettings'

const SITES = 'GET /api/organization/copilot/sites'
const SAVE = 'PUT /api/organization/copilot/sites'
const SET = 'PUT /api/organization/copilot'
const ACTIONS = 'GET /api/organization/copilot/actions'
const SAVE_ACTIONS = 'PUT /api/organization/copilot/actions'
const OFF = json({ enabled: false, sites: [] })
const ACME: ActiveOrganization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'admin',
  permissions: ['copilot:manage', 'copilot:use', 'organization:read'],
  result_export_enabled: true,
  result_files_enabled: true,
  public_data: true,
  mail_access: 'off',
  calendar_access: 'off',
  mail_sending: 'off',
  copilot_access: 'off',
  support_available: false,
  forge_home: false,
}

afterEach(() => vi.restoreAllMocks())

it('trois choix ; coupé au départ, sans liste de sites (AC-14)', async () => {
  const user = userEvent.setup()
  const onChanged = vi.fn()
  const spy = mockFetch({
    [SET]: [json({ ...ACME, copilot_access: 'standard' }), apiError(403, 'permission_denied')],
    [SITES]: json({ sites: [] }),
    [ACTIONS]: OFF,
  })
  render(<OrganizationSettings organization={ACME} onChanged={onChanged} />)
  const group = screen.getByRole('group', { name: 'Copilote du navigateur' })
  const choices = within(group).getAllByRole<HTMLInputElement>('radio')
  expect(choices.map((choice) => choice.checked)).toEqual([true, false, false])
  expect(calls(spy)).toEqual([])
  expect(screen.queryByLabelText('Interdire un site')).toBeNull()

  await user.click(screen.getByLabelText('Pages standard'))
  expect(callsTo(spy, SET)[0].body).toEqual({ access: 'standard' })
  await waitFor(() => expect(screen.getByLabelText('Pages standard')).toBeChecked())
  expect(onChanged).toHaveBeenCalledOnce()

  // Refused: what is shown stays what the server has.
  await user.click(screen.getByLabelText('Pages standard et confidentielles'))
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(screen.getByLabelText('Pages standard')).toBeChecked()
})

it('interdit et autorise un site ; la liste affichée est celle du serveur', async () => {
  const user = userEvent.setup()
  const spy = mockFetch({
    [SITES]: json({ sites: ['mabanque.fr'] }),
    [ACTIONS]: OFF,
    [SAVE]: [
      json({ sites: ['exemple.com', 'mabanque.fr'] }),
      apiError(422, 'validation_error'),
      json({ sites: ['exemple.com'] }),
    ],
  })
  render(
    <OrganizationSettings organization={{ ...ACME, copilot_access: 'standard' }} onChanged={vi.fn()} />,
  )
  const list = await screen.findByRole('list', { name: 'Sites interdits' })
  const field = screen.getByLabelText('Interdire un site')
  await user.type(field, 'https://www.exemple.com/a{Enter}')
  expect(await within(list).findByText('exemple.com')).toBeVisible()
  expect(callsTo(spy, SAVE)[0].body).toEqual({
    sites: ['mabanque.fr', 'https://www.exemple.com/a'],
  })
  expect(field).toHaveValue('')

  await user.type(field, 'pas un site{Enter}')
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(field).toHaveValue('pas un site')

  await user.click(screen.getByRole('button', { name: 'Autoriser mabanque.fr' }))
  await waitFor(() => expect(within(list).queryByText('mabanque.fr')).toBeNull())
  expect(callsTo(spy, SAVE)[2].body).toEqual({ sites: ['exemple.com'] })
})

it('agir : coupé, puis permis sur les seuls sites ajoutés (spec 043, AC-1)', async () => {
  const user = userEvent.setup()
  const spy = mockFetch({
    [SITES]: json({ sites: [] }),
    [ACTIONS]: OFF,
    [SAVE_ACTIONS]: [
      json({ enabled: true, sites: [] }),
      json({ enabled: true, sites: ['crm.example.com'] }),
      apiError(403, 'permission_denied'),
    ],
  })
  render(
    <OrganizationSettings organization={{ ...ACME, copilot_access: 'standard' }} onChanged={vi.fn()} />,
  )
  const acts = await screen.findByLabelText('Agir sur les pages')
  await waitFor(() => expect(acts).toBeEnabled())
  expect(acts).not.toBeChecked()
  expect(screen.queryByLabelText('Site où agir')).toBeNull()
  await user.click(acts)
  await user.type(await screen.findByLabelText('Site où agir'), 'crm.example.com{Enter}')
  const list = await screen.findByRole('list', { name: 'Sites où agir' })
  expect(within(list).getByText('crm.example.com')).toBeVisible()
  expect(callsTo(spy, SAVE_ACTIONS).map((call) => call.body)).toEqual([
    { enabled: true, sites: [] },
    { enabled: true, sites: ['crm.example.com'] },
  ])
  // Refused: what is shown stays what the server has.
  await user.click(acts)
  expect(await screen.findByRole('alert')).toBeVisible()
  expect(acts).toBeChecked()
})

it('absent sans la permission', () => {
  const spy = mockFetch({})
  const permissions = ACME.permissions.filter((p) => p !== 'copilot:manage')
  render(<OrganizationSettings organization={{ ...ACME, permissions }} onChanged={vi.fn()} />)
  expect(screen.queryByText('Copilote du navigateur')).toBeNull()
  expect(calls(spy)).toEqual([])
})
