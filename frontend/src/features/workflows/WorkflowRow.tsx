import { useId } from 'react'
import { accessLabel } from '../../lib/agents'
import { PERSONAL_SOURCES } from '../../lib/personalSources'
import type { WaitingRun, WorkflowSummary } from '../../lib/api'
import { messageFor, workflowPartialAccessMessage } from '../../lib/errors'
import {
  ADMINISTRATORS_SEE,
  RUNS_MAY_STOP,
  SCOPE_SENTENCES,
  stillWaiting,
  waitingLabel,
} from '../../lib/workflows'
import { AgentRow, Facts } from '../agents/Catalogue'
import { Deletion } from '../agents/Deletion'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'
import { StepList } from './StepList'

/**
 * A workflow, mine or received, among the agents (FR-1): what waits for me comes before its
 * description.
 */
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
      tag={workflow.method === null ? 'Workflow' : 'Méthode'}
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

/**
 * The sheet of a workflow: its runs that wait for me (FR-18), and what I may do with it. Only its
 * owner changes, shares or deletes it; whoever received it sees whose it is and what it does, never
 * its instructions nor the name of a base (spec 020, FR-5).
 */
export function WorkflowSheet({ workflow, onLaunch, onEdit, onAnswer, onDelete }: SheetProps) {
  const baseId = useId()
  const waiting = stillWaiting(workflow.waiting_runs)
  const { is_owner: isMine, owner_name: ownerName } = workflow
  const readable = workflow.readable_knowledge_bases
  const total = workflow.total_knowledge_bases
  const personal = workflow.source !== 'bases'
  const mayLaunch = personal || readable > 0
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
      {(mayLaunch || isMine) && (
        <div className="flex flex-wrap gap-2">
          {mayLaunch && (
            <button type="button" onClick={onLaunch} className={MAIN_BUTTON}>
              Lancer
            </button>
          )}
          {isMine && (
            <button type="button" onClick={onEdit} className={BUTTON}>
              Modifier
            </button>
          )}
        </div>
      )}
      {!personal && (readable === 0 || (!isMine && readable < total)) && (
        <p className="rounded-lg bg-page px-4 py-3.5 text-pretty wrap-anywhere">
          {readable === 0
            ? messageFor('no_readable_knowledge_base', { purpose: 'workflow', owner: workflow })
            : workflowPartialAccessMessage({ readable, total })}
        </p>
      )}
      {!isMine && (
        <>
          <Facts
            facts={[
              {
                term: 'Propriétaire',
                value: ownerName ?? 'Sans propriétaire',
                warn: ownerName === null,
              },
              workflow.source !== 'bases'
                ? { term: 'Cherche dans', value: PERSONAL_SOURCES[workflow.source].mine }
                : { term: 'Vos accès', value: accessLabel(workflow), warn: readable === 0 },
            ]}
          />
          <Contents workflow={workflow} />
        </>
      )}
      {workflow.scope !== null && (
        <p className="text-sm text-pretty text-muted">
          {SCOPE_SENTENCES[workflow.scope]} {ADMINISTRATORS_SEE}
        </p>
      )}
      {isMine && (
        <Deletion label="Supprimer le workflow" name={workflow.name} onDelete={onDelete}>
          {RUNS_MAY_STOP} {endOfWaits(waiting.length)}C'est définitif.
        </Deletion>
      )}
    </div>
  )
}

/** What a workflow received does, and asks before its launch: plain text of its author. */
function Contents({ workflow: { steps, questions } }: { workflow: WorkflowSummary }) {
  return (
    <>
      <div className="space-y-2">
        <h3 className="font-semibold">Étapes</h3>
        <StepList steps={steps} />
      </div>
      {questions.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-semibold">Questions au lancement</h3>
          <ul aria-label="Questions au lancement" className="space-y-1 text-pretty wrap-anywhere">
            {questions.map((question, i) => (
              <li key={i}>{question.text}</li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}

/** FR-32: what the deletion does to my own runs that wait. */
function endOfWaits(count: number): string {
  if (count === 0) return ''
  return count === 1
    ? "L'exécution qui attend votre accord s'arrêtera, et son budget mis de côté vous sera rendu. "
    : `Les ${count} exécutions qui attendent votre accord s'arrêteront, et leur budget mis de côté vous sera rendu. `
}
