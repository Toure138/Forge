import type { WorkflowRunStep } from '../../lib/api'
import { BLOCK_LABELS, IS_PAID } from '../../lib/workflows'

interface Props {
  steps: readonly WorkflowRunStep[]
  /** « Payant » beside the steps that call a model (spec 019, FR-2). */
  showPaid?: boolean
}

/** The steps of a workflow, by their block and their name (plain text): never what they ask for. */
export function StepList({ steps, showPaid = false }: Props) {
  return (
    <ol aria-label="Étapes" className="border-t border-line">
      {steps.map((step, i) => (
        <li key={i} className="flex gap-3 border-b border-line py-2.5">
          <span className="shrink-0 text-muted">{i + 1}.</span>
          <span className="min-w-0 wrap-anywhere">
            <span className="font-semibold">{BLOCK_LABELS[step.block]}</span> : {step.name}
          </span>
          {showPaid && IS_PAID[step.block] && (
            <>
              {' '}
              <span className="ml-auto shrink-0 self-start rounded border border-line px-1.5 text-[0.8125rem] text-muted">
                Payant
              </span>
            </>
          )}
        </li>
      ))}
    </ol>
  )
}
