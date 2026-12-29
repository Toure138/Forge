import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type ActiveOrganization, type OrganizationSummary, listMembers } from '../../lib/api'
import { type FetchCall, apiError, callsTo, json, jsonResponse, mockFetch } from '../../test/fetch'
import { ACTIVE_ORGANIZATION_KEY, useOrganizations } from './useOrganizations'

const ACME: OrganizationSummary = { id: 'org-acme', name: 'Acme', role: 'admin', deletion: null }
const GLOBEX: OrganizationSummary = { id: 'org-globex', name: 'Globex', role: 'member', deletion: null }
const DELETION = { due_at: '2027-01-12T10:00:00Z', can_cancel: true }
const PERMISSIONS: Record<string, ActiveOrganization['permissions']> = {
  'org-acme': ['agents:use', 'audit:read', 'members:manage', 'members:read', 'organization:read'],
  'org-globex': ['agents:use', 'organization:leave', 'organization:read'],
}

/** `GET /api/organization` answers the organization named by the header. */
function activeFor(call: FetchCall): Response {
  const orgId = call.headers.get('X-Organization-Id') ?? ''
  const summary = [ACME, GLOBEX].find((o) => o.id === orgId)
  if (summary === undefined) return jsonResponse({ code: 'organization_not_found' }, 404)
  return jsonResponse({ ...summary, permissions: PERMISSIONS[orgId] })
}

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

describe('useOrganizations', () => {
  it('restores the remembered organization only if still a member', async () => {
    localStorage.setItem(ACTIVE_ORGANIZATION_KEY, 'org-globex')
    mockFetch({ 'GET /api/organizations': json([ACME, GLOBEX]), 'GET /api/organization': activeFor })

    const remembered = renderHook(() => useOrganizations())

    await waitFor(() => expect(remembered.result.current.state.status).toBe('ready'))
    expect(remembered.result.current.state).toMatchObject({ active: { id: 'org-globex' } })
    remembered.unmount()

    localStorage.setItem(ACTIVE_ORGANIZATION_KEY, 'org-left-since')
    const stale = renderHook(() => useOrganizations())

    await waitFor(() => expect(stale.result.current.state.status).toBe('ready'))
    expect(stale.result.current.state).toMatchObject({ active: { id: 'org-acme' } })
    expect(localStorage.getItem(ACTIVE_ORGANIZATION_KEY)).toBe('org-acme')
  })

  it('loads permissions of the active organization', async () => {
    const spy = mockFetch({
      'GET /api/organizations': json([ACME, GLOBEX]),
      'GET /api/organization': activeFor,
    })

    const { result } = renderHook(() => useOrganizations())

    await waitFor(() => expect(result.current.state.status).toBe('ready'))
    expect(result.current.state).toMatchObject({
      organizations: [ACME, GLOBEX],
      active: { id: 'org-acme', role: 'admin', permissions: PERMISSIONS['org-acme'] },
    })
    const [active] = callsTo(spy, 'GET /api/organization')
    expect(active.headers.get('X-Organization-Id')).toBe('org-acme')
  })

  it('switches to another organization and remembers it', async () => {
    mockFetch({ 'GET /api/organizations': json([ACME, GLOBEX]), 'GET /api/organization': activeFor })
    const { result } = renderHook(() => useOrganizations())
    await waitFor(() => expect(result.current.state.status).toBe('ready'))

    act(() => result.current.switchTo('org-globex'))

    await waitFor(() =>
      expect(result.current.state).toMatchObject({
        active: { id: 'org-globex', permissions: PERMISSIONS['org-globex'] },
      }),
    )
    expect(localStorage.getItem(ACTIVE_ORGANIZATION_KEY)).toBe('org-globex')
  })

  it('has no organization when the list is empty', async () => {
    localStorage.setItem(ACTIVE_ORGANIZATION_KEY, 'org-acme')
    mockFetch({ 'GET /api/organizations': json([]) })

    const { result } = renderHook(() => useOrganizations())

    await waitFor(() => expect(result.current.state.status).toBe('none'))
    expect(localStorage.getItem(ACTIVE_ORGANIZATION_KEY)).toBeNull()
  })

  it('refresh keeps the active organization, or falls back after leaving it', async () => {
    const spy = mockFetch({
      'GET /api/organizations': [json([ACME, GLOBEX]), json([ACME, GLOBEX]), json([ACME])],
      'GET /api/organization': activeFor,
    })
    const { result } = renderHook(() => useOrganizations())
    await waitFor(() => expect(result.current.state.status).toBe('ready'))
    act(() => result.current.switchTo('org-globex'))
    await waitFor(() => expect(result.current.state).toMatchObject({ active: { id: 'org-globex' } }))

    act(() => result.current.refresh())
    await waitFor(() => expect(callsTo(spy, 'GET /api/organizations')).toHaveLength(2))
    await waitFor(() => expect(result.current.state).toMatchObject({ active: { id: 'org-globex' } }))

    act(() => result.current.refresh())
    await waitFor(() =>
      expect(result.current.state).toMatchObject({ organizations: [ACME], active: { id: 'org-acme' } }),
    )
  })

  it('prefers a usable organization, and never opens a suspended one (spec 030)', async () => {
    localStorage.setItem(ACTIVE_ORGANIZATION_KEY, 'org-acme')
    const suspended = { ...ACME, deletion: DELETION }
    const spy = mockFetch({
      'GET /api/organizations': json([suspended, GLOBEX]),
      'GET /api/organization': activeFor,
    })
    const { result } = renderHook(() => useOrganizations())
    await waitFor(() => expect(result.current.state).toMatchObject({ active: { id: 'org-globex' } }))

    act(() => result.current.switchTo('org-acme'))
    expect(result.current.state).toMatchObject({ status: 'suspended', organization: suspended })
    act(() => result.current.switchTo('org-globex'))
    await waitFor(() => expect(result.current.state).toMatchObject({ active: { id: 'org-globex' } }))

    const asked = callsTo(spy, 'GET /api/organization')
    expect(asked.map((call) => call.headers.get('X-Organization-Id'))).toEqual([
      'org-globex',
      'org-globex',
    ])
  })

  it('an organization suspended while it is open shows it, on any call (spec 030, AC-5)', async () => {
    const suspended = { ...ACME, deletion: DELETION }
    mockFetch({
      'GET /api/organizations': [json([ACME, GLOBEX]), json([suspended, GLOBEX])],
      'GET /api/organization': activeFor,
      'GET /api/organization/members': apiError(409, 'organization_suspended'),
    })
    const { result } = renderHook(() => useOrganizations())
    await waitFor(() => expect(result.current.state.status).toBe('ready'))

    await act(async () => {
      await listMembers('org-acme').catch(() => undefined)
    })

    // Not the other organization: the person must see what happened to this one.
    await waitFor(() =>
      expect(result.current.state).toMatchObject({ status: 'suspended', organization: suspended }),
    )
  })

  it('reports an error when the list cannot be loaded', async () => {
    mockFetch({ 'GET /api/organizations': json({ code: 'boom', message: 'x' }, 500) })

    const { result } = renderHook(() => useOrganizations())

    await waitFor(() => expect(result.current.state).toEqual({ status: 'error', code: 'boom' }))
  })
})
