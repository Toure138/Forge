import type { WorkflowRunStep } from '../../lib/api'
import { BLOCK_LABELS } from '../../lib/workflows'

/** The steps of a workflow, by their block and their name (plain text): never what they ask for. */
export function StepList({ steps }: { steps: readonly WorkflowRunStep[] }) {
  return (
    <ol aria-label="Étapes" className="border-t border-line">
      {steps.map((step, i) => (
        <li key={i} className="flex gap-3 border-b border-line py-2.5">
          <span className="shrink-0 text-muted">{i + 1}.</span>
          <span className="min-w-0 wrap-anywhere">
            <span className="font-semibold">{BLOCK_LABELS[step.block]}</span> : {step.name}
          </span>
        </li>
      ))}
    </ol>
  )
}
