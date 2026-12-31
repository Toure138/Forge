import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ActiveOrganization } from '../../lib/api'
import { apiError, callsTo, json, mockFetch } from '../../test/fetch'
import { PERMISSIONS_OF } from '../../test/fixtures'
import { OrganizationSettings } from './OrganizationSettings'

const ACME: ActiveOrganization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'owner',
  permissions: PERMISSIONS_OF.owner,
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
const PREVIEW = {
  due_at: '2027-01-12T10:00:00Z',
  members: 4,
  knowledge_bases: 1,
  documents: 12,
}
const PATH = '/api/organization/deletion'
const DELETE = { name: "Supprimer l'organisation" }

function show(organization = ACME, schedule = json({ due_at: PREVIEW.due_at, can_cancel: true })) {
  const spy = mockFetch({
    [`GET ${PATH}`]: json(PREVIEW),
    [`POST ${PATH}`]: schedule,
    'GET /api/organization/copilot/sites': json({ sites: [] }),
    'GET /api/organization/mail-sending': json({ mode: 'off', domain: null, batch_limit: 30, person_limit: 50, organization_limit: 200 }),
    'GET /api/organization/public-data': json({ enabled: true }),
    'GET /api/organization/web': json({
      enabled: false,
      only_listed: false,
      sites: [],
      available: true,
    }),
  })
  const onChanged = vi.fn()
  render(<OrganizationSettings organization={organization} onChanged={onChanged} />)
  return { spy, onChanged }
}

const open = async () => {
  await userEvent.click(screen.getByRole('button', DELETE))
  return screen.findByRole('alertdialog', { name: 'Supprimer « Acme » ?' })
}

afterEach(() => vi.restoreAllMocks())

describe('DeleteOrganization', () => {
  it.each(['admin', 'member', 'guest'] as const)('is not offered to: %s (AC-1)', (role) => {
    show({ ...ACME, role, permissions: PERMISSIONS_OF[role] })
    expect(screen.queryByRole('button', DELETE)).not.toBeInTheDocument()
  })

  it('says the date and the numbers, and waits for the exact name (AC-2)', async () => {
    const { spy, onChanged } = show()

    const box = await open()
    expect(box).toHaveAccessibleDescription(
      "4 membres, 1 base, 12 documents L'accès est coupé tout de suite pour tout le monde. " +
        'Tout sera effacé le 12 janvier 2027. Vous pouvez annuler jusque-là.',
    )
    const field = screen.getByLabelText("Nom de l'organisation")
    expect(field).toHaveFocus()
    for (const wrong of ['acme', 'Acme ', 'Globex']) {
      await userEvent.clear(field)
      await userEvent.type(field, `${wrong}{Enter}`)
      expect(screen.getByRole('button', DELETE)).toBeDisabled()
    }
    expect(callsTo(spy, `POST ${PATH}`)).toHaveLength(0)

    await userEvent.clear(field)
    await userEvent.type(field, 'Acme')
    await userEvent.click(screen.getByRole('button', DELETE))
    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
    expect(callsTo(spy, `POST ${PATH}`)[0].body).toEqual({ name: 'Acme' })
  })

  it('Escape closes it on its button; a refusal is said without closing it', async () => {
    show(ACME, apiError(409, 'organization_name_mismatch'))
    await open()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.getByRole('button', DELETE)).toHaveFocus())
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()

    await open()
    await userEvent.keyboard('Acme{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Le nom saisi n'est pas celui de l'organisation.",
    )
  })
})
