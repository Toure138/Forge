import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type OpenSupportAccess,
  decideSupport,
  listOpenSupport,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatDateTime } from '../../lib/format'
import { BUTTON } from '../agents/styles'

const EVERY_MS = 60_000

interface Props {
  organization: ActiveOrganization
  /** Changes when a decision was taken elsewhere on the page: read again at once. */
  version: number
  onStopped: () => void
}

/**
 * « Accès de support ouvert jusqu'au … » above every screen (spec 031, FR-8), for whoever may
 * know it; « Arrêter » for an Owner. Read again every minute and when the page comes back in
 * sight. A reading that fails keeps what was shown.
 */
export function SupportBanner({ organization, version, onStopped }: Props) {
  const [open, setOpen] = useState<OpenSupportAccess[]>([])
  const [said, setSaid] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const busy = useRef(false)
  const orgId = organization.id

  const read = useCallback(
    () => listOpenSupport(orgId).then(setOpen, () => undefined),
    [orgId],
  )
  useEffect(() => {
    void read()
    const timer = window.setInterval(() => void read(), EVERY_MS)
    const onBack = () => {
      if (document.visibilityState === 'visible') void read()
    }
    window.addEventListener('focus', onBack)
    document.addEventListener('visibilitychange', onBack)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onBack)
      document.removeEventListener('visibilitychange', onBack)
    }
  }, [read, version])

  const stop = async (access: OpenSupportAccess) => {
    if (busy.current) return
    busy.current = true
    setError(null)
    try {
      await decideSupport(orgId, access.id, 'stop')
      setSaid('Accès de support arrêté.')
      setOpen((shown) => shown.filter((other) => other.id !== access.id))
      // The button is gone with its line.
      document.querySelector('h1')?.focus()
      onStopped()
    } catch (err) {
      setError(errorMessage(err))
      void read()
    } finally {
      busy.current = false
    }
  }

  const canStop = organization.permissions.includes('support:manage')
  return (
    <>
      {/* Always here: what appears in it is announced. */}
      <div role="status" className="shrink-0">
        {open.map((access) => (
          <div
            key={access.id}
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-warn px-4 py-2 split:px-7"
          >
            <p className="min-w-0 font-medium">
              Accès de support ouvert jusqu'au {formatDateTime(access.expires_at)}
            </p>
            {canStop && (
              <button
                type="button"
                aria-label="Arrêter l'accès de support"
                onClick={() => void stop(access)}
                className={BUTTON}
              >
                Arrêter
              </button>
            )}
          </div>
        ))}
        {open.length === 0 && said !== null && <p className="sr-only">{said}</p>}
      </div>
      {error !== null && (
        <p role="alert" className="shrink-0 px-4 py-2 text-sm text-danger split:px-7">
          {error}
        </p>
      )}
    </>
  )
}
