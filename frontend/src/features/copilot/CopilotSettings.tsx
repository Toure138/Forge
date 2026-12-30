import { useEffect, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type CopilotAccess,
  getCopilotSites,
  setCopilotAccess,
  setCopilotSites,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { FORBIDDEN_SITES } from '../organizations/siteWords'
import { SiteList } from '../organizations/SiteList'

const CHOICES = [
  ['off', 'Coupé'],
  ['standard', 'Pages standard'],
  ['confidential', 'Pages standard et confidentielles'],
] as const

interface Props {
  organization: ActiveOrganization
  onSet: () => void
}

/**
 * What the organization allows of the browser copilot (spec 042, FR-20, FR-21), for whoever has
 * `copilot:manage`. No site that somebody visited is ever shown: Forge does not tell.
 */
export function CopilotSettings({ organization, onSet }: Props) {
  const [access, setAccess] = useState(organization.copilot_access)
  const [error, setError] = useState<string | null>(null)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)

  const choose = async (next: CopilotAccess) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      setAccess((await setCopilotAccess(organization.id, next)).copilot_access)
      onSet()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      setBusy(false)
    }
  }

  return (
    <section className="space-y-2">
      <fieldset className="space-y-2">
        <legend className="mb-2 font-semibold">Copilote du navigateur</legend>
        {CHOICES.map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="copilot-access"
              checked={access === value}
              aria-disabled={isBusy}
              onChange={() => void choose(value)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {access !== 'off' && <ForbiddenSites orgId={organization.id} />}
    </section>
  )
}

function ForbiddenSites({ orgId }: { orgId: string }) {
  const [sites, setSites] = useState<string[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let isCurrent = true
    getCopilotSites(orgId).then(
      (read) => isCurrent && setSites(read),
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  return (
    <SiteList
      sites={sites}
      unread={error}
      words={FORBIDDEN_SITES}
      save={async (next) => setSites(await setCopilotSites(orgId, next))}
    />
  )
}
