import { type ReactNode, useId, useRef, useState } from 'react'
import { ApiError, cancelOrganizationDeletion } from '../../lib/api'
import { deletedOn, errorMessage } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import { PageHeader } from '../layout/PageHeader'
import { LeaveOrganization } from './LeaveOrganization'
import type { SuspendedOrganization as Organization } from './useOrganizations'

interface Props {
  organization: Organization
  /** The organization is usable again. */
  onCancelled: () => void
  /** Left, or no longer as it was: the parent reloads the organizations. */
  onChanged: () => void
  children?: ReactNode
}

/** The deletion is no longer asked, or the organization is gone: only the list can tell. */
const OVERTAKEN: ReadonlySet<string> = new Set(['deletion_not_scheduled', 'organization_not_found'])

/** All that is left of an organization whose deletion is asked (spec 030, FR-4 and FR-8). */
export function SuspendedOrganization({ organization, onCancelled, onChanged, children }: Props) {
  const [error, setError] = useState<string | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const busy = useRef(false)
  const dateId = useId()

  const onCancel = async () => {
    if (busy.current) return
    busy.current = true
    setCancelling(true)
    setError(null)
    try {
      await cancelOrganizationDeletion(organization.id)
      onCancelled()
    } catch (err) {
      busy.current = false
      setCancelling(false)
      if (err instanceof ApiError && OVERTAKEN.has(err.code)) onChanged()
      else setError(errorMessage(err))
    }
  }

  return (
    <>
      <PageHeader>
        <h1
          tabIndex={-1}
          aria-describedby={dateId}
          className="min-w-0 truncate text-xl leading-tight font-bold outline-none"
        >
          {organization.name}
        </h1>
      </PageHeader>
      <main className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 split:p-7">
        <p id={dateId} className="text-pretty">
          {deletedOn(organization.deletion.due_at)}
        </p>
        {organization.deletion.can_cancel && (
          // Not `disabled`: a focused button that becomes disabled loses the focus.
          <button
            type="button"
            aria-disabled={cancelling}
            onClick={() => void onCancel()}
            className={BUTTON}
          >
            Annuler la suppression
          </button>
        )}
        {error !== null && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        <LeaveOrganization organization={organization} onLeft={onChanged} />
        {children}
      </main>
    </>
  )
}
