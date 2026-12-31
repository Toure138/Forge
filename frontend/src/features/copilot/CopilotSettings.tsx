import { useEffect, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type CopilotAccess,
  type CopilotActionsSetting,
  getCopilotActions,
  getCopilotSites,
  setCopilotAccess,
  setCopilotActions,
  setCopilotSites,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { ACTION_SITES, FORBIDDEN_SITES } from '../organizations/siteWords'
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
      <h3 id="copilot-access" className="font-semibold">
        Copilote du navigateur
      </h3>
      <fieldset aria-labelledby="copilot-access" className="space-y-2">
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
      {access !== 'off' && (
        <>
          <ForbiddenSites orgId={organization.id} />
          <Actions orgId={organization.id} />
        </>
      )}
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

/** Whether it may act on pages, and on which sites only (spec 043, FR-1). */
function Actions({ orgId }: { orgId: string }) {
  const [setting, setSetting] = useState<CopilotActionsSetting | null>(null)
  const [error, setError] = useState<string | null>(null)
  const busy = useRef(false)

  useEffect(() => {
    let isCurrent = true
    getCopilotActions(orgId).then(
      (read) => isCurrent && setSetting(read),
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  const turn = async (enabled: boolean) => {
    if (setting === null || busy.current) return
    busy.current = true
    setError(null)
    try {
      setSetting(await setCopilotActions(orgId, { ...setting, enabled }))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
    }
  }

  return (
    <div className="space-y-2 pt-2">
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={setting?.enabled ?? false}
          disabled={setting === null}
          onChange={(e) => void turn(e.target.checked)}
        />
        Agir sur les pages
      </label>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {setting?.enabled && (
        <SiteList
          sites={setting.sites}
          words={ACTION_SITES}
          save={async (sites) => setSetting(await setCopilotActions(orgId, { enabled: true, sites }))}
        />
      )}
    </div>
  )
}
