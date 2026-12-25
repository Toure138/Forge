import { useId } from 'react'
import type { WaitingRun, WorkflowSummary } from '../../lib/api'
import {
  ADMINISTRATORS_SEE,
  SCOPE_SENTENCES,
  stillWaiting,
  waitingLabel,
} from '../../lib/workflows'
import { AgentRow } from '../agents/Catalogue'
import { Deletion } from '../agents/Deletion'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'

/** One of my workflows, among my agents (FR-1): what waits for me comes before its description. */
export function WorkflowRow({
  workflow,
  current,
  onOpen,
  onAnswer,
}: {
  workflow: WorkflowSummary
  current: boolean
  onOpen: () => void
  /** Opens a run that waits for me. */
  onAnswer: (run: WaitingRun) => void
}) {
  const waiting = stillWaiting(workflow.waiting_runs).at(0)
  return (
    <AgentRow
      name={workflow.name}
      tag="Workflow"
      detail={waiting === undefined ? workflow.description : waitingLabel(waiting)}
      side=""
      warn={waiting === undefined ? undefined : 'detail'}
      current={current}
      onOpen={onOpen}
      action={
        waiting !== undefined && (
          <button
            type="button"
            aria-label={`Répondre à « ${workflow.name} »`}
            onClick={() => onAnswer(waiting)}
            className={BUTTON}
          >
            Répondre
          </button>
        )
      }
    />
  )
}

interface SheetProps {
  workflow: WorkflowSummary
  onLaunch: () => void
  onEdit: () => void
  /** Opens a run that waits for me. */
  onAnswer: (run: WaitingRun) => void
  /** Throws the refusal of the server. */
  onDelete: () => Promise<void>
}

/** The sheet of a workflow: its runs that wait for me (FR-18), and what I may do with it. */
export function WorkflowSheet({ workflow, onLaunch, onEdit, onAnswer, onDelete }: SheetProps) {
  const baseId = useId()
  const waiting = stillWaiting(workflow.waiting_runs)
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-[1.625rem] leading-tight font-bold wrap-anywhere">{workflow.name}</h2>
        {workflow.description !== '' && (
          <p className="mt-1.5 text-pretty wrap-anywhere whitespace-pre-line text-muted">
            {workflow.description}
          </p>
        )}
      </div>
      {waiting.length > 0 && (
        <ul
          aria-label="Exécutions en attente"
          className="space-y-2 rounded-lg bg-page px-4 py-3.5 text-warn"
        >
          {waiting.map((run) => (
            <li key={run.run_id} className="flex items-center justify-between gap-4">
              <span id={`${baseId}-${run.run_id}`} className="min-w-0">
                {waitingLabel(run)} (étape {run.step_index + 1})
              </span>{' '}
              <button
                type="button"
                aria-describedby={`${baseId}-${run.run_id}`}
                onClick={() => onAnswer(run)}
                className={`${BUTTON} text-ink`}
              >
                Répondre
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={onLaunch} className={MAIN_BUTTON}>
          Lancer
        </button>
        <button type="button" onClick={onEdit} className={BUTTON}>
          Modifier
        </button>
      </div>
      {workflow.scope !== null && (
        <p className="text-sm text-pretty text-muted">
          {SCOPE_SENTENCES[workflow.scope]} {ADMINISTRATORS_SEE}
        </p>
      )}
      <Deletion label="Supprimer le workflow" name={workflow.name} onDelete={onDelete}>
        {endOfWaits(waiting.length)}C'est définitif.
      </Deletion>
    </div>
  )
}

/** FR-32: what the deletion does to the runs that wait. */
function endOfWaits(count: number): string {
  if (count === 0) return ''
  return count === 1
    ? "L'exécution qui attend votre accord s'arrêtera, et son budget mis de côté vous sera rendu. "
    : `Les ${count} exécutions qui attendent votre accord s'arrêteront, et leur budget mis de côté vous sera rendu. `
}
