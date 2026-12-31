import { useCallback, useEffect, useRef, useState } from 'react'
import { type EmailRule, type EmailRules, listRules, stopRule, stopRules } from '../../lib/api'
import { RULE_REASON_LABELS, RULE_STATUS_LABELS } from '../../lib/emailRules'
import { errorMessage } from '../../lib/errors'
import { formatDate, formatDeadline } from '../../lib/format'
import { BUTTON, DANGER_BUTTON } from '../agents/styles'

/**
 * My rules by which emails leave without a click, whatever the conversation (spec 045, FR-9): what
 * each says, what it sent, and « Couper », that holds for the next email. Nothing without any.
 */
export function MyEmailRules({ orgId }: { orgId: string }) {
  const [found, setFound] = useState<EmailRules | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)

  const read = useCallback(
    () =>
      listRules(orgId).then(setFound, (failure: unknown) => setError(errorMessage(failure))),
    [orgId],
  )
  useEffect(() => void read(), [read])

  const stop = async (ask: () => Promise<unknown>) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      await ask()
      await read()
      heading.current?.focus()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      busy.current = false
      setBusy(false)
    }
  }

  const rules = found?.rules ?? []
  if (rules.length === 0 && error === null) return null
  const active = rules.filter(({ status }) => status === 'active')
  return (
    <section aria-label="Envois automatiques" className="mt-4 max-w-2xl space-y-3 border-t border-line pt-4">
      <h3 ref={heading} tabIndex={-1} className="font-semibold outline-none">
        Envois automatiques
      </h3>
      {active.length > 0 && (
        <button
          type="button"
          aria-disabled={isBusy}
          onClick={() => void stop(() => stopRules(orgId))}
          className={DANGER_BUTTON}
        >
          Couper tous mes envois automatiques
        </button>
      )}
      {error !== null && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      <ul className="space-y-2">
        {rules.map((rule) => (
          <Rule
            key={rule.id}
            rule={rule}
            isBusy={isBusy}
            onStop={() => void stop(() => stopRule(orgId, rule.id))}
          />
        ))}
      </ul>
    </section>
  )
}

function Rule({ rule, isBusy, onStop }: { rule: EmailRule; isBusy: boolean; onStop: () => void }) {
  const isActive = rule.status === 'active'
  const reason = rule.reason === null ? '' : ` : ${RULE_REASON_LABELS[rule.reason]}`
  return (
    <li className="space-y-2 rounded-lg border border-line px-4 py-3">
      <p className="font-semibold wrap-anywhere">{rule.method}</p>
      <p className={isActive ? 'text-ok' : 'text-warn'}>
        {RULE_STATUS_LABELS[rule.status]}
        {isActive ? ` jusqu'à ${formatDeadline(rule.ends_at)}` : reason}
      </p>
      <p>
        {rule.sent_total} {rule.sent_total > 1 ? 'messages envoyés' : 'message envoyé'}
        {rule.last_sent_at !== null && `, le dernier le ${formatDate(rule.last_sent_at)}`}
      </p>
      {isActive && <p>Encore {rule.left} aujourd'hui au plus</p>}
      {rule.text !== null && (
        <details>
          <summary className="cursor-pointer py-1 underline">Voir la règle</summary>
          <div className="space-y-2 pt-2">
            <p className="font-semibold wrap-anywhere">{rule.subject}</p>
            <p className="wrap-anywhere whitespace-pre-wrap">{rule.text}</p>
            <p className="wrap-anywhere">
              {[...rule.recipients, ...rule.sources.map(({ name }) => name)].join(', ')}
            </p>
            <ol className="list-decimal space-y-1 pl-5">
              {rule.steps.map((step, place) => (
                <li key={place} className="wrap-anywhere">
                  {step}
                </li>
              ))}
            </ol>
            <p>
              {rule.per_sending} par envoi, {rule.per_day} par jour, {rule.every_days} jours entre
              deux messages à la même adresse
            </p>
          </div>
        </details>
      )}
      {rule.status !== 'ended' && (
        <button
          type="button"
          aria-label={`${isActive ? 'Couper' : 'Retirer'} l'envoi automatique de ${rule.method}`}
          aria-disabled={isBusy}
          onClick={onStop}
          className={isActive ? DANGER_BUTTON : BUTTON}
        >
          {isActive ? 'Couper' : 'Retirer'}
        </button>
      )}
    </li>
  )
}
