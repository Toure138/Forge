import { messageFor } from '../../lib/errors'
import { BLOCK_LABELS, waitingLabel } from '../../lib/workflows'
import { WorkflowFrame } from './WorkflowFrame'
import type { FollowedRun, WorkflowRunState } from './useWorkflowRun'

/**
 * A run in progress: for now its steps and how it ends. Its answers (T022) and its result (T023)
 * take the place of what `Outcome` says.
 */
export function WorkflowRun({ run, onClose }: { run: FollowedRun; onClose: () => void }) {
  const { name, steps, state } = run
  const current = state.status === 'working' ? state.progress?.step_index : undefined
  return (
    <WorkflowFrame title={name} takesFocus onBack={onClose}>
      <div className="space-y-6">
        <Outcome state={state} />
        <ol aria-label="Étapes" className="border-t border-line">
          {steps.map((step, i) => (
            <li
              key={i}
              aria-current={i === current ? 'step' : undefined}
              className="flex gap-3 border-b border-line py-2.5 aria-[current=step]:bg-control"
            >
              <span className="shrink-0 pl-2 text-muted">{i + 1}.</span>
              <span className="min-w-0 wrap-anywhere">
                <span className="font-semibold">{BLOCK_LABELS[step.block]}</span> : {step.name}
                {i === current && ' (en cours)'}
              </span>
            </li>
          ))}
        </ol>
      </div>
    </WorkflowFrame>
  )
}

function Outcome({ state }: { state: WorkflowRunState }) {
  if (state.status === 'failed') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code, { purpose: 'workflow' })}
      </p>
    )
  }
  return (
    <p role="status" className="text-pretty">
      {state.status === 'working' &&
        "Exécution en cours. Gardez cet écran ouvert : le quitter ou fermer la page l'arrête."}
      {state.status === 'waiting' &&
        `${waitingLabel(state.approval)}. L'écran pour répondre n'est pas encore disponible.`}
      {state.status === 'finished' &&
        "L'exécution est terminée. Son résultat ne peut pas encore être affiché."}
    </p>
  )
}
