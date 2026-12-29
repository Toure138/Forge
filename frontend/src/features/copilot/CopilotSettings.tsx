import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type CopilotAccess,
  getCopilotSites,
  setCopilotAccess,
  setCopilotSites,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { BUTTON, FIELD } from '../agents/styles'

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
  const [typed, setTyped] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const busy = useRef(false)
  const field = useRef<HTMLInputElement>(null)
  const id = useId()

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

  /** The list kept is the server's: what is typed comes back as the site it means. */
  const save = async (next: string[], said: string) => {
    if (busy.current) return
    busy.current = true
    setError(null)
    setMessage(null)
    try {
      setSites(await setCopilotSites(orgId, next))
      setMessage(said)
      setTyped('')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
      field.current?.focus()
    }
  }
  const add = (e: FormEvent) => {
    e.preventDefault()
    if (sites !== null && typed.trim() !== '') void save([...sites, typed.trim()], 'Site interdit.')
  }

  return (
    <div className="space-y-2 pt-2">
      <form noValidate onSubmit={add} className="space-y-2">
        <label htmlFor={id} className="block text-sm font-medium">
          Interdire un site
        </label>
        <div className="flex flex-wrap gap-2">
          <input
            ref={field}
            id={id}
            value={typed}
            maxLength={253}
            autoComplete="off"
            placeholder="exemple.com"
            onChange={(e) => setTyped(e.target.value)}
            className={`${FIELD} max-w-sm`}
          />
          <button type="submit" disabled={sites === null || typed.trim() === ''} className={BUTTON}>
            Interdire
          </button>
        </div>
      </form>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <p role="status" className="text-sm text-ok empty:hidden">
        {message}
      </p>
      {sites !== null && sites.length > 0 && (
        <ul aria-label="Sites interdits" className="max-w-sm divide-y divide-line text-sm">
          {sites.map((site) => (
            <li key={site} className="flex items-center justify-between gap-2 py-1.5">
              <span className="min-w-0 break-all">{site}</span>
              <button
                type="button"
                aria-label={`Autoriser ${site}`}
                onClick={() =>
                  void save(
                    sites.filter((other) => other !== site),
                    'Site autorisé.',
                  )
                }
                className={BUTTON}
              >
                Autoriser
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
