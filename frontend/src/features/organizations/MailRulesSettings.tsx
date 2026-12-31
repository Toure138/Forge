import { useEffect, useRef, useState } from 'react'
import {
  type OrganizationRules,
  allowRules,
  getOrganizationRules,
  stopOrganizationRules,
} from '../../lib/api'
import { RULE_REASON_LABELS, RULE_STATUS_LABELS } from '../../lib/emailRules'
import { errorMessage } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { DANGER_BUTTON } from '../agents/styles'

/**
 * Whether people may let emails leave without a click, and what does now (spec 045, FR-11, FR-12):
 * who, until when and how many; never a text, a method nor an address.
 */
export function MailRulesSettings({ orgId }: { orgId: string }) {
  const [found, setFound] = useState<OrganizationRules | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)

  useEffect(() => {
    let isCurrent = true
    getOrganizationRules(orgId).then(
      (read) => isCurrent && setFound(read),
      (failure: unknown) => isCurrent && setError(errorMessage(failure)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  const change = async (ask: () => Promise<OrganizationRules>) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      setFound(await ask())
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      busy.current = false
      setBusy(false)
    }
  }

  const rules = found?.rules ?? []
  const active = rules.filter(({ status }) => status === 'active').length
  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Envois automatiques</h3>
      {found !== null && (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={found.allowed}
            aria-disabled={isBusy}
            onChange={(event) => void change(() => allowRules(orgId, event.target.checked))}
          />
          Permettre les envois sans clic, selon une règle
        </label>
      )}
      {active > 0 && (
        <p className="text-sm text-warn">
          {active > 1 ? `${active} règles actives` : '1 règle active'}
        </p>
      )}
      {rules.length > 0 && (
        <ul aria-label="Règles" className="space-y-1 text-sm">
          {rules.map((rule) => (
            <li key={rule.id} className="wrap-anywhere">
              {rule.author} : {RULE_STATUS_LABELS[rule.status].toLowerCase()}
              {rule.reason !== null && ` (${RULE_REASON_LABELS[rule.reason]})`}, {rule.sent_total}{' '}
              {rule.sent_total > 1 ? 'envoyés' : 'envoyé'}
              {rule.status === 'active' && `, fin le ${formatDate(rule.ends_at)}`}
            </li>
          ))}
        </ul>
      )}
      {active > 0 && (
        <button
          type="button"
          aria-disabled={isBusy}
          onClick={() => void change(() => stopOrganizationRules(orgId))}
          className={DANGER_BUTTON}
        >
          Couper tous les envois automatiques
        </button>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  )
}
