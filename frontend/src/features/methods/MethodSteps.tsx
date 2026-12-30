import type { MethodStep } from '../../lib/api'
import { CAPABILITY_LABELS } from '../../lib/missions'

/** The tasks of a method, by what they do and their name (plain text): never what they ask for. */
export function MethodSteps({ steps }: { steps: readonly MethodStep[] }) {
  return (
    <ol aria-label="Tâches" className="border-t border-line">
      {steps.map((step, i) => (
        <li key={i} className="flex gap-3 border-b border-line py-2.5">
          <span className="shrink-0 text-muted">{i + 1}.</span>
          <span className="min-w-0 wrap-anywhere">
            <span className="font-semibold">{CAPABILITY_LABELS[step.capability]}</span> : {step.name}
          </span>
        </li>
      ))}
    </ol>
  )
}
