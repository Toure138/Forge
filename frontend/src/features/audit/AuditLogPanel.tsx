import { messageFor } from '../../lib/errors'
import { formatDateTime } from '../../lib/format'
import {
  ACTION_LABELS,
  ADMIN_ACCESS_NOTE,
  OUTCOME_LABELS,
  actorLabel,
  detailLines,
  isHighlighted,
  targetLabel,
} from './auditFormat'
import { SMALL_BUTTON } from '../agents/styles'
import { useAuditLog } from './useAuditLog'

const cell = 'px-3 py-2.5 text-left align-top'
/** Up to this many, the details are shown: opening them would only cost a press. */
const FEW_LINES = 1

/**
 * Read-only audit log of the active organization (FR-40, AC-48). Spec 004: the actions on the
 * knowledge bases and the usage log (FR-66, FR-67); an admin access to a base is highlighted
 * (FR-12). Every value is rendered as React text. The details of an entry are opened on demand
 * (spec 046, FR-10): nothing is left out nor summed up.
 */
export function AuditLogPanel({ orgId }: { orgId: string }) {
  const { state, loadOlder } = useAuditLog(orgId)

  return (
    <section className="space-y-3">
      {state.status === 'loading' && (
        <p className="text-sm text-muted">Chargement du journal…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && state.items.length === 0 && (
        <p className="text-sm text-muted">Aucun événement dans le journal.</p>
      )}
      {state.status === 'ready' && state.items.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label="Journal d'audit" className="w-full text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th className={cell}>Date</th>
                <th className={cell}>Auteur</th>
                <th className={cell}>Action</th>
                <th className={cell}>Cible</th>
                <th className={cell}>Résultat</th>
                <th className={cell}>Détails</th>
              </tr>
            </thead>
            <tbody>
              {state.items.map((event) => (
                <tr
                  key={event.id}
                  className={
                    isHighlighted(event)
                      ? 'border-b border-line bg-control'
                      : 'border-b border-line'
                  }
                >
                  <td className={`${cell} whitespace-nowrap`}>
                    <time dateTime={event.occurred_at}>{formatDateTime(event.occurred_at)}</time>
                  </td>
                  <td className={cell}>{actorLabel(event)}</td>
                  <td className={cell}>
                    {isHighlighted(event) ? (
                      <>
                        <mark className="rounded border border-warn px-1 font-semibold text-warn">
                          {ACTION_LABELS[event.action]}
                        </mark>
                        <div className="text-xs text-warn">{ADMIN_ACCESS_NOTE}</div>
                      </>
                    ) : (
                      ACTION_LABELS[event.action]
                    )}
                  </td>
                  <td className={cell} title={event.target_id ?? undefined}>
                    {targetLabel(event)}
                  </td>
                  <td className={cell}>
                    <span
                      className={
                        event.outcome === 'denied'
                          ? 'font-medium text-danger'
                          : event.outcome === 'error'
                            ? 'font-medium text-warn'
                            : 'text-ok'
                      }
                    >
                      {OUTCOME_LABELS[event.outcome]}
                    </span>
                  </td>
                  <td className={`${cell} wrap-anywhere`}>
                    <Details lines={detailLines(event)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {state.status === 'ready' && state.moreError !== null && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.moreError)}
        </p>
      )}
      {state.status === 'ready' && state.nextBeforeId !== null && (
        <button
          type="button"
          disabled={state.loadingMore}
          onClick={() => void loadOlder()}
          className={SMALL_BUTTON}
        >
          Plus ancien
        </button>
      )}
    </section>
  )
}

function Details({ lines }: { lines: readonly string[] }) {
  const list = lines.map((line) => <div key={line}>{line}</div>)
  if (lines.length <= FEW_LINES) return list
  return (
    <details>
      <summary className="w-fit cursor-pointer text-muted underline underline-offset-3">
        {lines.length} détails
      </summary>
      <div className="pt-1.5">{list}</div>
    </details>
  )
}
