import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type ActiveOrganization,
  type OrganizationDeletion,
  type OrganizationSummary,
  getActiveOrganization,
  listMyOrganizations,
  setOnOrganizationSuspended,
} from '../../lib/api'

/**
 * Last organization chosen, used as the default of a new tab. Not a secret, and always revalidated
 * against the list of the user's organizations. The active organization itself is per tab (R10):
 * it lives in this hook's state, and every request names it (`X-Organization-Id`).
 */
export const ACTIVE_ORGANIZATION_KEY = 'forge.activeOrganizationId'

type Ready = {
  status: 'ready'
  organizations: OrganizationSummary[]
  active: ActiveOrganization
  switching: boolean
}

/** An organization whose deletion is asked: it answers nothing but its end (spec 030). */
export type SuspendedOrganization = OrganizationSummary & { deletion: OrganizationDeletion }

type Suspended = {
  status: 'suspended'
  organizations: OrganizationSummary[]
  organization: SuspendedOrganization
  switching: boolean
}

export type OrganizationsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'none' }
  | Ready
  | Suspended

export interface Organizations {
  state: OrganizationsState
  /** Makes `organizationId` the active organization of this tab. */
  switchTo: (organizationId: string) => void
  /** Reloads the list and the active organization (preferring `organizationId` when given). */
  refresh: (organizationId?: string) => void
}

function readRemembered(): string | null {
  try {
    return localStorage.getItem(ACTIVE_ORGANIZATION_KEY)
  } catch {
    return null
  }
}

function remember(organizationId: string | null): void {
  try {
    if (organizationId === null) localStorage.removeItem(ACTIVE_ORGANIZATION_KEY)
    else localStorage.setItem(ACTIVE_ORGANIZATION_KEY, organizationId)
  } catch {
    // Storage unavailable (private mode): the choice is simply not remembered.
  }
}

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

function isSuspended(organization: OrganizationSummary): organization is SuspendedOrganization {
  return organization.deletion !== null
}

/**
 * The user's organizations and the one to make active: `asked` if still a member, even suspended;
 * else the last one of this browser, then the first of the list, a usable one before a suspended.
 */
async function fetchOrganizations(asked: string | null): Promise<OrganizationsState> {
  try {
    const organizations = await listMyOrganizations()
    if (organizations.length === 0) return { status: 'none' }
    const usable = organizations.filter((o) => !isSuspended(o))
    const remembered = readRemembered()
    const target =
      organizations.find((o) => o.id === asked) ??
      usable.find((o) => o.id === remembered) ??
      usable[0] ??
      organizations.find((o) => o.id === remembered) ??
      organizations[0]
    if (isSuspended(target)) {
      return { status: 'suspended', organizations, organization: target, switching: false }
    }
    const active = await getActiveOrganization(target.id)
    return { status: 'ready', organizations, active, switching: false }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

export function useOrganizations(): Organizations {
  const [state, setState] = useState<OrganizationsState>({ status: 'loading' })
  // The active organization of THIS tab (another tab may have changed localStorage since), or the
  // one being switched to.
  const activeId = useRef<string | null>(null)
  // Only the latest load or switch may update the state.
  const generation = useRef(0)

  const apply = useCallback((next: OrganizationsState) => {
    if (next.status === 'ready' || next.status === 'suspended') {
      const { id } = next.status === 'ready' ? next.active : next.organization
      activeId.current = id
      remember(id)
    } else if (next.status === 'none') {
      activeId.current = null
      remember(null)
    }
    setState(next)
  }, [])

  const load = useCallback(
    (preferredId?: string) => {
      const current = ++generation.current
      void fetchOrganizations(preferredId ?? activeId.current).then((next) => {
        if (current === generation.current) apply(next)
      })
    },
    [apply],
  )

  useEffect(() => {
    let mounted = true
    const current = ++generation.current
    void fetchOrganizations(null).then((next) => {
      if (mounted && current === generation.current) apply(next)
    })
    // Suspended while it is open here: the list says until when (spec 030, FR-4).
    setOnOrganizationSuspended(() => {
      if (mounted) load()
    })
    return () => {
      mounted = false
      setOnOrganizationSuspended(null)
    }
  }, [apply, load])

  const switchTo = useCallback(
    (organizationId: string) => {
      if (state.status !== 'ready' && state.status !== 'suspended') return
      const { organizations } = state
      const target = organizations.find((o) => o.id === organizationId)
      const current = ++generation.current
      if (target !== undefined && isSuspended(target)) {
        apply({ status: 'suspended', organizations, organization: target, switching: false })
        return
      }
      const previousId = activeId.current
      activeId.current = organizationId
      setState({ ...state, switching: true })
      getActiveOrganization(organizationId)
        .then((active) => {
          if (current !== generation.current) return
          apply({ status: 'ready', organizations, active, switching: false })
        })
        .catch(() => {
          // No longer a member, or another failure: start again from the server's list.
          if (current !== generation.current) return
          activeId.current = previousId
          load()
        })
    },
    [apply, load, state],
  )

  return { state, switchTo, refresh: load }
}
