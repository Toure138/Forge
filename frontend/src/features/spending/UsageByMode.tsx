import { type ReactNode, useEffect, useId, useState } from 'react'
import { ApiError, type OrganizationUsage, getOrganizationUsage } from '../../lib/api'
import { USAGE_LABELS } from '../../lib/choice'
import { formatSpending } from '../../lib/models'
import { BUTTON } from '../agents/styles'
import { Loaded } from './Loaded'
import type { Loadable } from './useSpending'

/**
 * What the models did this month, by mode and by models (spec 038, FR-15): numbers only, neither a
 * person nor a conversation. Read when it is asked for.
 */
export function UsageByMode({ orgId }: { orgId: string }) {
  const titleId = useId()
  const panelId = useId()
  const [isOpen, setIsOpen] = useState(false)
  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Usage du mois
      </h2>
      <button
        type="button"
        aria-expanded={isOpen}
        aria-controls={isOpen ? panelId : undefined}
        onClick={() => setIsOpen(!isOpen)}
        className={`${BUTTON} mt-3`}
      >
        Par mode et par modèle
      </button>
      {isOpen && (
        <div id={panelId}>
          <Usage orgId={orgId} />
        </div>
      )}
    </section>
  )
}

function Usage({ orgId }: { orgId: string }) {
  const [state, setState] = useState<Loadable<OrganizationUsage>>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let isCurrent = true
    getOrganizationUsage(orgId).then(
      (value) => isCurrent && setState({ status: 'ready', value }),
      (error: unknown) =>
        isCurrent &&
        setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, attempt])

  return (
    <Loaded
      state={state}
      onRetry={() => {
        setState({ status: 'loading' })
        setAttempt(attempt + 1)
      }}
    >
      {({ by_mode, by_models }) =>
        by_mode.length === 0 ? (
          <p className="mt-3 text-muted">Aucun usage ce mois-ci.</p>
        ) : (
          <>
            <Numbers label="Usage par mode" heads={['Mode', 'Exécutions', 'Automatiques', 'Dépense']}>
              {by_mode.map((use) => (
                <Row
                  key={use.mode}
                  name={USAGE_LABELS[use.mode]}
                  // The choice itself has no model to choose.
                  numbers={[
                    use.runs,
                    use.mode === 'choice' ? '—' : use.automatic,
                    formatSpending(use.cost_usd),
                  ]}
                />
              ))}
            </Numbers>
            <Numbers label="Usage par modèles" heads={['Modèles', 'Exécutions', 'Dépense']}>
              {by_models.map((use) => (
                <Row
                  key={use.models.join()}
                  name={use.models.join(', ')}
                  numbers={[use.runs, formatSpending(use.cost_usd)]}
                />
              ))}
            </Numbers>
          </>
        )
      }
    </Loaded>
  )
}

function Numbers({ label, heads, children }: {
  label: string
  heads: readonly string[]
  children: ReactNode
}) {
  return (
    <div className="mt-4 overflow-x-auto">
      <table aria-label={label} className="w-full text-left">
        <thead className="border-b border-line text-sm text-muted">
          <tr>
            {heads.map((head, place) => (
              <th
                key={head}
                scope="col"
                className={`py-2.5 font-normal ${place === 0 ? '' : 'pl-4 text-right'}`}
              >
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

function Row({ name, numbers }: { name: string; numbers: readonly (string | number)[] }) {
  return (
    <tr className="border-b border-line">
      <th scope="row" className="py-3 align-top font-normal wrap-anywhere">
        {name}
      </th>
      {numbers.map((value, place) => (
        <td
          key={place}
          className="py-3 pl-4 text-right align-top whitespace-nowrap tabular-nums"
        >
          {value}
        </td>
      ))}
    </tr>
  )
}
