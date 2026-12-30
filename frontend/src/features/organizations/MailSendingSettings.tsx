import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import {
  type MailSendingMode,
  type MailSendingSetting,
  getMailSending,
  setMailSending,
} from '../../lib/api'
import { MAIL_SENDING_LABELS } from '../../lib/emails'
import { errorMessage } from '../../lib/errors'
import { BUTTON, FIELD } from '../agents/styles'

const MODES: readonly MailSendingMode[] = ['off', 'domain', 'any']
/** What Forge itself refuses to exceed (FR-15). */
const LIMITS = [
  ['batch_limit', 'Messages par envoi', 30],
  ['person_limit', 'Messages par personne et par jour', 50],
  ['organization_limit', "Messages pour l'organisation et par jour", 200],
] as const

/** What the organization allows of the sending of emails (spec 041, FR-15, FR-18), off at first. */
export function MailSendingSettings({ orgId, onSet }: { orgId: string; onSet: () => void }) {
  const [setting, setSetting] = useState<MailSendingSetting | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)
  const id = useId()

  useEffect(() => {
    let isCurrent = true
    getMailSending(orgId).then(
      (read) => isCurrent && setSetting(read),
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  const change = (next: Partial<MailSendingSetting>) => {
    setSaved(false)
    setSetting((before) => before && { ...before, ...next })
  }

  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (busy.current || setting === null) return
    setSaved(false)
    const domain = setting.domain?.trim() || null
    if (setting.mode === 'domain' && domain === null) {
      setError('Indiquez le domaine de votre organisation.')
      return
    }
    const wrong = LIMITS.find(
      ([key, , most]) => !Number.isInteger(setting[key]) || setting[key] < 1 || setting[key] > most,
    )
    if (wrong !== undefined) {
      setError(`${wrong[1]} : de 1 à ${wrong[2]}.`)
      return
    }
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      setSetting(await setMailSending(orgId, { ...setting, domain }))
      setSaved(true)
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
      <h3 className="font-semibold">Envoi de courriels</h3>
      {setting !== null && (
        <form noValidate onSubmit={(event) => void save(event)} className="space-y-3">
          <fieldset className="space-y-2">
            <legend className="text-sm">Envoi depuis le Gmail de chaque personne</legend>
            {MODES.map((mode) => (
              <label key={mode} className="flex items-center gap-2 text-sm">
                <input
                  type="radio"
                  name="mail-sending"
                  checked={setting.mode === mode}
                  onChange={() => change({ mode })}
                />
                {MAIL_SENDING_LABELS[mode]}
              </label>
            ))}
          </fieldset>
          {setting.mode === 'domain' && (
            <div className="max-w-sm">
              <label htmlFor={`${id}-domain`} className="block text-sm font-medium">
                Domaine
              </label>
              <input
                id={`${id}-domain`}
                value={setting.domain ?? ''}
                maxLength={254}
                autoComplete="off"
                spellCheck={false}
                placeholder="exemple.com"
                onChange={(event) => change({ domain: event.target.value })}
                className={FIELD}
              />
            </div>
          )}
          {setting.mode !== 'off' &&
            LIMITS.map(([key, label, most]) => (
              <div key={key} className="max-w-sm">
                <label htmlFor={`${id}-${key}`} className="block text-sm font-medium">
                  {label}
                </label>
                <input
                  id={`${id}-${key}`}
                  type="number"
                  min={1}
                  max={most}
                  value={Number.isNaN(setting[key]) ? '' : setting[key]}
                  onChange={(event) => change({ [key]: event.target.valueAsNumber })}
                  className={FIELD}
                />
              </div>
            ))}
          <button type="submit" aria-disabled={isBusy} className={BUTTON}>
            Enregistrer
          </button>
        </form>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <p role="status" className="text-sm text-ok empty:hidden">
        {saved ? "L'envoi de courriels est enregistré." : null}
      </p>
    </section>
  )
}
