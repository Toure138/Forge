import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Handler, apiError, callsTo, mockFetch, noContent } from '../../test/fetch'
import { SuspendedOrganization } from './SuspendedOrganization'
import type { SuspendedOrganization as Organization } from './useOrganizations'

const ACME: Organization = {
  id: 'org-acme',
  name: 'Acme',
  role: 'owner',
  deletion: { due_at: '2027-01-12T10:00:00Z', can_cancel: true },
}
const CANCEL = 'DELETE /api/organization/deletion'

function show(routes: Record<string, Handler>, organization = ACME) {
  const spy = mockFetch(routes)
  const onCancelled = vi.fn()
  const onChanged = vi.fn()
  render(
    <SuspendedOrganization
      organization={organization}
      onCancelled={onCancelled}
      onChanged={onChanged}
    />,
  )
  return { spy, onCancelled, onChanged }
}

const cancel = () =>
  userEvent.click(screen.getByRole('button', { name: 'Annuler la suppression' }))

afterEach(() => vi.restoreAllMocks())

describe('SuspendedOrganization', () => {
  it('an Owner takes the deletion back (AC-7)', async () => {
    const { spy, onCancelled } = show({ [CANCEL]: noContent() })
    expect(screen.getByText('Cette organisation sera supprimée le 12 janvier 2027.')).toBeVisible()

    await cancel()

    await waitFor(() => expect(onCancelled).toHaveBeenCalledOnce())
    expect(callsTo(spy, CANCEL)[0].headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('anyone else can only leave (AC-5)', async () => {
    const deletion = { ...ACME.deletion, can_cancel: false }
    const { onChanged } = show(
      { 'POST /api/organization/leave': noContent() },
      { ...ACME, role: 'guest', deletion },
    )
    expect(screen.getAllByRole('button')).toHaveLength(1)

    await userEvent.click(screen.getByRole('button', { name: "Quitter l'organisation" }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirmer le départ' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
  })

  it('a failure is said and may be tried again; one already taken back reloads the list', async () => {
    const answers = [apiError(500, 'boom'), apiError(409, 'deletion_not_scheduled')]
    const { onChanged, onCancelled } = show({ [CANCEL]: (call) => answers.shift()!(call) })

    await cancel()
    expect(await screen.findByRole('alert')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Annuler la suppression' })).toHaveFocus()

    await cancel()
    await waitFor(() => expect(onChanged).toHaveBeenCalledOnce())
    expect(onCancelled).not.toHaveBeenCalled()
  })
})
