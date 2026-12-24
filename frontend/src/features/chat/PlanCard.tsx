import { useId, useState } from 'react'
import type { AnalysisPlan, PlannedDocument } from '../../lib/api'
import { PLAN_LIMIT_MESSAGES, messageFor } from '../../lib/errors'
import { formatTime } from '../../lib/format'
import { DOCUMENTS_SENTENCES, formatSpending, modelRefLabel } from '../../lib/models'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import type { Refusal } from './refusal'
import { useArrival } from './useArrival'

interface Props {
  plan: AnalysisPlan
  /** An answer, or the next request, on its way to the server. */
  busy: 'approving' | 'refusing' | 'replacing' | null
  /** Why the last answer was refused; the plan still waits. */
  refusal: Refusal | null
  /** With the documents kept only, at least one. */
  onApprove: (documentIds: string[]) => void
  onRefuse: () => void
}

/**
 * The plan of an analysis (spec 012, FR-3, FR-4): what was understood, the documents, which can be
 * taken away, the model that will receive them, the maximum cost, and what may go wrong. The names
 * and the understanding are untrusted: React text only. The focus comes here when it appears.
 */
export function PlanCard({ plan, busy, refusal, onApprove, onRefuse }: Props) {
  const titleId = useId()
  const costId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const [removed, setRemoved] = useState<readonly string[]>([])
  const kept = plan.documents.filter((d) => !removed.includes(d.document_id))
  const warnings = warningsOf(plan, kept)

  const toggle = (id: string, keep: boolean) =>
    setRemoved((ids) => (keep ? ids.filter((other) => other !== id) : [...ids, id]))

  return (
    <section
      aria-labelledby={titleId}
      className="space-y-5 rounded-lg border border-edge p-4 split:p-5"
    >
      <div>
        <h3
          id={titleId}
          ref={title}
          tabIndex={-1}
          className="scroll-my-10 text-xl leading-snug font-bold outline-none"
        >
          Plan à approuver
        </h3>
        <p className="mt-1 text-sm text-pretty text-muted">
          Aucun document n'est lu en entier sans votre accord. Ce plan reste valable jusqu'à{' '}
          {formatTime(plan.expires_at)}.
        </p>
      </div>

      {plan.understanding !== '' && (
        <div>
          <h4 className="font-semibold">Ce que l'Analyste a compris</h4>
          <p className="mt-1 wrap-anywhere text-pretty">{plan.understanding}</p>
        </div>
      )}

      <fieldset disabled={busy !== null}>
        <legend className="font-semibold">Documents à lire</legend>
        <ul className="mt-2 border-t border-line">
          {plan.documents.map((document) => (
            <DocumentRow
              key={document.document_id}
              document={document}
              kept={kept.includes(document)}
              onToggle={toggle}
            />
          ))}
        </ul>
        <p
          role="status"
          className={`mt-2 text-sm ${kept.length === 0 ? 'text-warn' : 'text-muted'}`}
        >
          {selectionSentence(kept.length, plan.documents.length)}
        </p>
      </fieldset>

      <dl className="grid gap-x-6 gap-y-4 split:grid-cols-2">
        <div>
          <dt className="font-semibold">Modèle</dt>
          <dd className="mt-1 break-words">{modelRefLabel(plan.model)}</dd>
          <dd className="text-sm text-muted">{DOCUMENTS_SENTENCES[plan.model.provider]}</dd>
        </div>
        <div>
          <dt className="font-semibold">Coût</dt>
          <dd id={costId} className="mt-1 font-semibold">
            {formatSpending(plan.max_cost_usd)} au plus
          </dd>
          <dd className="text-sm text-pretty text-muted">
            C'est un maximum pour toute l'analyse : la dépense réelle est en général plus basse.
          </dd>
        </div>
      </dl>

      {warnings.length > 0 && (
        <ul aria-label="À savoir" className="space-y-1.5 text-[0.9375rem] text-pretty text-warn">
          {warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}

      {refusal !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(refusal.code, {
            model: plan.model.display_name,
            spending: refusal.spending,
          })}
        </p>
      )}

      {/* `aria-disabled` while the answer is sent: a disabled button would lose the focus. */}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={kept.length === 0}
          aria-disabled={busy !== null}
          aria-describedby={costId}
          onClick={() => busy === null && onApprove(kept.map((d) => d.document_id))}
          className={DARK_BUTTON}
        >
          Approuver et lire
        </button>
        <button
          type="button"
          aria-disabled={busy !== null}
          onClick={() => busy === null && onRefuse()}
          className={BUTTON}
        >
          Refuser
        </button>
      </div>
    </section>
  )
}

function DocumentRow({
  document,
  kept,
  onToggle,
}: {
  document: PlannedDocument
  kept: boolean
  onToggle: (id: string, keep: boolean) => void
}) {
  const partial = kept && document.partial
  return (
    <li className="border-b border-line">
      <label className="flex min-h-13 cursor-pointer items-center gap-3 py-2 has-disabled:cursor-default">
        <input
          type="checkbox"
          className="size-5 shrink-0 accent-brand"
          checked={kept}
          onChange={(e) => onToggle(document.document_id, e.target.checked)}
        />
        <span className="min-w-0 leading-snug">
          <span className={`wrap-anywhere ${kept ? '' : 'text-muted line-through'}`}>
            {document.name}
          </span>{' '}
          <span className={`block text-sm ${partial ? 'text-warn' : 'text-muted'}`}>
            {kept ? pagesOf(document) : 'ne sera pas lu'}
          </span>
        </span>
      </label>
    </li>
  )
}

/** The pages are counted from the length of the text: « environ ». */
function pagesOf({ pages, planned_pages, partial }: PlannedDocument): string {
  const read = `environ ${planned_pages} ${planned_pages > 1 ? 'pages' : 'page'}`
  return partial ? `en partie : ${read} sur ${pages}` : read
}

function selectionSentence(kept: number, total: number): string {
  if (kept === 0) return 'Gardez au moins un document, ou refusez le plan.'
  const count = `${kept} ${kept > 1 ? 'documents' : 'document'}`
  const read = kept > 1 ? 'seront lus' : 'sera lu'
  return kept === total
    ? `${count} ${read}. Décochez ceux que vous ne voulez pas.`
    : `${count} sur ${total} ${read}.`
}

/** What may go wrong with the documents `kept`: « volume » needs one read in part, as on the server. */
function warningsOf(plan: AnalysisPlan, kept: readonly PlannedDocument[]): string[] {
  const warnings = plan.limits
    .filter((limit) => limit !== 'volume' || kept.some((d) => d.partial))
    .map((limit) => PLAN_LIMIT_MESSAGES[limit])
  if (plan.listing_incomplete) {
    warnings.push(
      "Vos bases contiennent beaucoup de documents : l'Analyste n'a pas pu tous les examiner pour proposer ce plan.",
    )
  }
  if (plan.may_stop_early) {
    warnings.push(
      "L'analyse peut s'arrêter avant la fin si elle atteint le coût maximal. Le résultat dira alors ce qui manque.",
    )
  }
  return warnings
}
