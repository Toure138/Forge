import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ActiveOrganization } from '../../lib/api'
import { apiError, callsTo, json, jsonResponse, mockFetch, noContent } from '../../test/fetch'
import { OrganizationSettings } from './OrganizationSettings'

const OWNER: ActiveOrganization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'owner',
  permissions: [
    'admins:manage',
    'agents:use',
    'audit:read',
    'members:manage',
    'members:read',
    'organization:leave',
    'organization:read',
    'organization:rename',
    'owners:manage',
  ],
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
const ADMIN: ActiveOrganization = {
  ...OWNER,
  role: 'admin',
  permissions: OWNER.permissions.filter(
    (p) => !['admins:manage', 'owners:manage', 'organization:rename'].includes(p),
  ),
}

async function leave() {
  await userEvent.click(screen.getByRole('button', { name: "Quitter l'organisation" }))
  await userEvent.click(screen.getByRole('button', { name: 'Confirmer le départ' }))
}

afterEach(() => vi.restoreAllMocks())

describe('OrganizationSettings', () => {
  it('rename is offered only with organization:rename', () => {
    const { unmount } = render(<OrganizationSettings organization={ADMIN} onChanged={vi.fn()} />)

    expect(screen.getByText('Acme')).toBeInTheDocument()
    expect(screen.getByText('Admin')).toBeInTheDocument()
    expect(screen.queryByLabelText('Nouveau nom')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Renommer' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: "Quitter l'organisation" })).toBeInTheDocument()
    unmount()

    render(<OrganizationSettings organization={OWNER} onChanged={vi.fn()} />)
    expect(screen.getByLabelText('Nouveau nom')).toHaveValue('Acme')
    expect(screen.getByRole('button', { name: 'Renommer' })).toBeInTheDocument()
  })

  it('renames and notifies the parent', async () => {
    const spy = mockFetch({ 'PATCH /api/organization': json({ ...OWNER, name: 'Acme SA' }) })
    const onChanged = vi.fn()
    render(<OrganizationSettings organization={OWNER} onChanged={onChanged} />)

    const input = screen.getByLabelText('Nouveau nom')
    await userEvent.clear(input)
    await userEvent.type(input, 'Acme SA')
    await userEvent.click(screen.getByRole('button', { name: 'Renommer' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Organisation renommée.')
    expect(onChanged).toHaveBeenCalledOnce()
    const [rename] = callsTo(spy, 'PATCH /api/organization')
    expect(rename.body).toEqual({ name: 'Acme SA' })
    expect(rename.headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('refuses an empty name without calling the server', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
    render(<OrganizationSettings organization={OWNER} onChanged={vi.fn()} />)

    await userEvent.clear(screen.getByLabelText('Nouveau nom'))
    await userEvent.click(screen.getByRole('button', { name: 'Renommer' }))

    expect(screen.getByRole('alert')).toHaveTextContent("Le nom de l'organisation est obligatoire.")
    expect(spy).not.toHaveBeenCalled()
  })

  it('leave shows translated last_owner error', async () => {
    mockFetch({ 'POST /api/organization/leave': apiError(409, 'last_owner') })
    const onChanged = vi.fn()
    render(<OrganizationSettings organization={OWNER} onChanged={onChanged} />)

    await leave()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "L'organisation doit garder au moins un Propriétaire.",
    )
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('leave notifies the parent on success', async () => {
    const spy = mockFetch({ 'POST /api/organization/leave': noContent() })
    const onChanged = vi.fn()
    render(<OrganizationSettings organization={ADMIN} onChanged={onChanged} />)

    await leave()

    await vi.waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
    expect(callsTo(spy, 'POST /api/organization/leave')[0].headers.get('X-Organization-Id')).toBe(
      'org-acme',
    )
  })

  it('leaving is asked first: the focus goes to the question, then back to the button', async () => {
    mockFetch({ 'POST /api/organization/leave': apiError(409, 'last_owner') })
    render(<OrganizationSettings organization={OWNER} onChanged={vi.fn()} />)
    const button = screen.getByRole('button', { name: "Quitter l'organisation" })

    await userEvent.click(button)
    expect(screen.getByRole('button', { name: 'Annuler' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(button).toHaveFocus()

    await leave() // refused
    await screen.findByRole('alert')
    expect(button).toHaveFocus()
  })

  it('leave can be cancelled', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
    render(<OrganizationSettings organization={ADMIN} onChanged={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: "Quitter l'organisation" }))
    await userEvent.click(screen.getByRole('button', { name: 'Annuler' }))

    expect(screen.queryByRole('button', { name: 'Confirmer le départ' })).not.toBeInTheDocument()
    expect(spy).not.toHaveBeenCalled()
  })
})

describe('permettre l’envoi vers Google (spec 022, FR-14, AC-9)', () => {
  const MANAGER: ActiveOrganization = {
    ...ADMIN,
    permissions: [...ADMIN.permissions, 'results:manage_export'],
  }
  const box = () => screen.getByRole('checkbox', { name: "Permettre l'envoi vers Google" })

  it('seulement avec results:manage_export', () => {
    const { unmount } = render(<OrganizationSettings organization={OWNER} onChanged={vi.fn()} />)
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
    unmount()
    render(<OrganizationSettings organization={MANAGER} onChanged={vi.fn()} />)
    expect(box()).toBeChecked()
  })

  it('couper puis rétablir : enregistré, annoncé, le parent relit', async () => {
    const spy = mockFetch({
      'PUT /api/organization/result-export': [
        json({ ...MANAGER, result_export_enabled: false }),
        json({ ...MANAGER, result_export_enabled: true }),
      ],
    })
    const onChanged = vi.fn()
    render(<OrganizationSettings organization={MANAGER} onChanged={onChanged} />)

    await userEvent.click(box())
    expect(await screen.findByRole('status')).toHaveTextContent(
      "L'envoi vers Google est coupé pour toute l'organisation.",
    )
    expect(box()).not.toBeChecked()
    await userEvent.click(box())
    expect(await screen.findByText("L'envoi vers Google est permis.")).toBeInTheDocument()
    expect(box()).toBeChecked()

    const calls = callsTo(spy, 'PUT /api/organization/result-export')
    expect(calls.map((c) => c.body)).toEqual([{ enabled: false }, { enabled: true }])
    expect(calls[0].headers.get('X-Organization-Id')).toBe('org-acme')
    expect(onChanged).toHaveBeenCalledTimes(2)
  })

  it('pendant l’enregistrement, la case garde le focus et un second appui n’envoie rien', async () => {
    // Seen in Chrome (T023): a focused checkbox that becomes `disabled` loses the focus.
    let answer: (response: Response) => void = () => {}
    const spy = mockFetch({
      'PUT /api/organization/result-export': () =>
        new Promise<Response>((resolve) => {
          answer = resolve
        }),
    })
    render(<OrganizationSettings organization={MANAGER} onChanged={vi.fn()} />)
    box().focus()
    await userEvent.keyboard(' ')

    expect(box()).not.toBeDisabled()
    expect(box()).toHaveAttribute('aria-disabled', 'true')
    expect(box()).toHaveFocus()
    await userEvent.keyboard(' ')
    expect(callsTo(spy, 'PUT /api/organization/result-export')).toHaveLength(1)

    answer(jsonResponse({ ...MANAGER, result_export_enabled: false }))
    expect(await screen.findByRole('status')).toHaveTextContent('coupé')
    expect(box()).not.toBeChecked()
    expect(box()).toHaveAttribute('aria-disabled', 'false')
    expect(box()).toHaveFocus()
  })

  it('refusé : le message, et la case revient', async () => {
    mockFetch({ 'PUT /api/organization/result-export': apiError(403, 'permission_denied') })
    render(<OrganizationSettings organization={MANAGER} onChanged={vi.fn()} />)
    await userEvent.click(box())
    expect(await screen.findByRole('alert')).not.toHaveTextContent('Raw server message')
    expect(box()).toBeChecked()
  })

  it('les fichiers d’un résultat se coupent à part (spec 036, FR-15, AC-8)', async () => {
    const spy = mockFetch({
      'PUT /api/organization/result-files': json({ ...MANAGER, result_files_enabled: false }),
    })
    const onChanged = vi.fn()
    render(<OrganizationSettings organization={MANAGER} onChanged={onChanged} />)
    const files = screen.getByRole('checkbox', {
      name: 'Permettre de télécharger un résultat en fichier',
    })
    expect(files).toBeChecked()
    await userEvent.click(files)
    expect(await screen.findByRole('status')).toHaveTextContent('coupé pour toute l')
    expect(files).not.toBeChecked()
    expect(box()).toBeChecked()
    expect(callsTo(spy, 'PUT /api/organization/result-files')[0].body).toEqual({ enabled: false })
    expect(onChanged).toHaveBeenCalledOnce()
  })
})


it('le réglage mail est réservé à la permission mail:manage', async () => {
  const onChanged = vi.fn()
  const organization: ActiveOrganization = { ...OWNER, permissions: [...OWNER.permissions, 'mail:manage'] }
  const fetch = mockFetch({ 'PUT /api/organization/mail-access': json({ ...organization, mail_access: 'confidential' }) })
  render(<OrganizationSettings organization={organization} onChanged={onChanged} />)
  expect(screen.getByRole('radio', { name: 'Coupée' })).toBeChecked()
  await userEvent.click(screen.getByRole('radio', { name: 'Permise, avec les modèles du confidentiel' }))
  expect(callsTo(fetch, 'PUT /api/organization/mail-access')[0].body).toEqual({ mode: 'confidential' })
  expect(screen.getByRole('radio', { name: 'Permise, avec les modèles du confidentiel' })).toBeChecked()
})

it("le réglage de l'agenda est à part de celui des courriels (spec 029, FR-14)", async () => {
  const permissions: ActiveOrganization['permissions'] = [...OWNER.permissions, 'mail:manage', 'calendar:manage']
  const organization: ActiveOrganization = { ...OWNER, permissions }
  const fetch = mockFetch({ 'PUT /api/organization/calendar-access': json({ ...organization, calendar_access: 'standard' }) })
  render(<OrganizationSettings organization={organization} onChanged={vi.fn()} />)
  const calendar = within(screen.getByRole('group', { name: "Accès à l'agenda dans les workflows" }))
  const mail = within(screen.getByRole('group', { name: 'Accès aux courriels dans les workflows' }))
  await userEvent.click(calendar.getByRole('radio', { name: 'Permise' }))
  expect(callsTo(fetch, 'PUT /api/organization/calendar-access')[0].body).toEqual({ mode: 'standard' })
  expect(calendar.getByRole('radio', { name: 'Permise' })).toBeChecked()
  expect(mail.getByRole('radio', { name: 'Coupée' })).toBeChecked()
})

it("l'envoi de courriels : coupé, puis vers le domaine, avec des limites plus basses (spec 041, AC-10)", async () => {
  const off = { mode: 'off', domain: null, batch_limit: 30, person_limit: 50, organization_limit: 200 }
  const saved = { ...off, mode: 'domain', domain: 'acme.example', batch_limit: 10 }
  const SETTING = '/api/organization/mail-sending'
  const fetch = mockFetch({ [`GET ${SETTING}`]: json(off), [`PUT ${SETTING}`]: json(saved) })
  const permissions: ActiveOrganization['permissions'] = [...OWNER.permissions, 'mail:manage_sending']
  render(<OrganizationSettings organization={{ ...OWNER, permissions }} onChanged={vi.fn()} />)
  expect(await screen.findByRole('radio', { name: 'Coupé' })).toBeChecked()
  expect(screen.queryByRole('spinbutton')).toBeNull()

  await userEvent.click(screen.getByRole('radio', { name: 'Vers notre domaine seulement' }))
  const save = screen.getByRole('button', { name: 'Enregistrer' })
  await userEvent.click(save)
  expect(screen.getByRole('alert')).toHaveTextContent('Indiquez le domaine')
  await userEvent.type(screen.getByRole('textbox', { name: 'Domaine' }), '@Acme.example')
  const batch = screen.getByRole('spinbutton', { name: 'Messages par envoi' })
  await userEvent.clear(batch)
  await userEvent.type(batch, '31')
  await userEvent.click(save)
  expect(screen.getByRole('alert')).toHaveTextContent('Messages par envoi : de 1 à 30.')
  expect(callsTo(fetch, `PUT ${SETTING}`)).toHaveLength(0)
  await userEvent.clear(batch)
  await userEvent.type(batch, '10')
  await userEvent.click(save)
  expect(await screen.findByText("L'envoi de courriels est enregistré.")).toBeInTheDocument()
  expect(callsTo(fetch, `PUT ${SETTING}`)[0].body).toEqual({ ...saved, domain: '@Acme.example' })
  expect(screen.getByRole('textbox', { name: 'Domaine' })).toHaveValue('acme.example')
})

it('données publiques : coupées puis relues, avec la seule permission du web (spec 051, AC-8)', async () => {
  const SETTING = '/api/organization/public-data'
  const spy = mockFetch({
    'GET /api/organization/web': json({ enabled: false, only_listed: false, sites: [], available: true }),
    [`GET ${SETTING}`]: json({ enabled: true }),
    [`PUT ${SETTING}`]: json({ enabled: false }),
  })
  const onChanged = vi.fn()
  render(
    <OrganizationSettings
      organization={{ ...ADMIN, permissions: ['web:manage'] }}
      onChanged={onChanged}
    />,
  )
  const box = await screen.findByRole('checkbox', { name: 'Permettre de chercher sur data.gouv.fr' })
  expect(box).toBeChecked()
  await userEvent.click(box)
  expect(await screen.findByText(/Les données publiques sont coupées/)).toBeVisible()
  expect(callsTo(spy, `PUT ${SETTING}`).map(({ body }) => body)).toEqual([{ enabled: false }])
  expect(onChanged).toHaveBeenCalledOnce()
})
