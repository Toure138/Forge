import { type ReactNode, useState } from 'react'
import type {
  ActiveOrganization,
  CitedSource,
  WorkflowProgress,
  WorkflowRunStep,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { readCount } from '../../lib/format'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { BLOCK_LABELS, stepTitle } from '../../lib/workflows'
import { BUTTON } from '../agents/styles'
import { RunProgress } from '../chat/RunProgress'
import { useArrival } from '../chat/useArrival'
import { ApprovalStep } from './ApprovalStep'
import { StopRunBox } from './StopRunBox'
import { WorkflowFrame } from './WorkflowFrame'
import { WorkflowResult } from './WorkflowResult'
import type { FollowedRun, RunEnd, WorkflowRunState, useWorkflowRun } from './useWorkflowRun'

type Answers = Pick<
  ReturnType<typeof useWorkflowRun>,
  'approve' | 'refuse' | 'retry' | 'stop'
>

interface Props extends Answers {
  organization: ActiveOrganization
  run: FollowedRun
  /** The launch of the same workflow. */
  onRelaunch: () => void
  onClose: () => void
}

/**
 * A run (FR-15 to FR-20): what it does or waits for, then its steps; at the end, its result. While
 * it works, leaving the page stops it, so it is asked first; a run that waits is kept by the
 * server.
 */
export function WorkflowRun({
  organization,
  run,
  approve,
  refuse,
  retry,
  stop,
  onRelaunch,
  onClose,
}: Props) {
  const { name, runId, steps, at, state } = run
  const orgId = organization.id
  const [leaving, setLeaving] = useState(false)
  const isAtWork =
    state.status === 'working' || (state.status === 'waiting' && state.busy === 'approving')
  useLeaveGuard(isAtWork, 'run')
  // Over, or waiting, while the question was asked: leaving stops nothing any more.
  if (leaving && !isAtWork) setLeaving(false)

  return (
    <WorkflowFrame
      title={name}
      status={STATUS[state.status]}
      takesFocus
      withSources={citationsOf(state).length > 0}
      onBack={() => (isAtWork ? setLeaving(true) : onClose())}
    >
      <div className="space-y-6">
        {leaving && <StopRunBox onStay={() => setLeaving(false)} onLeave={onClose} />}
        {state.status === 'opening' &&
          (state.again ? (
            <End>Vérification de l'exécution…</End>
          ) : (
            <p className="text-muted">Ouverture de l'exécution…</p>
          ))}
        {state.status === 'unreachable' && (
          <End alert action={<Again label="Réessayer" onClick={retry} />}>
            {messageFor(state.code, { purpose: 'workflow' })}
          </End>
        )}
        {state.status === 'unfinished' && (
          <End action={<Again label="Réessayer" onClick={retry} />}>
            La connexion a été coupée et l'exécution n'est pas encore terminée. Réessayez dans un
            instant.
          </End>
        )}
        {state.status === 'working' && (
          <RunProgress
            title="Exécution en cours"
            step={stepTitle(steps, at)}
            details={detailsOf(steps, at, state.progress)}
            read={
              state.progress?.block === 'read'
                ? { done: state.progress.documents_read, total: state.progress.documents_total }
                : null
            }
            hint="Cela peut durer plusieurs minutes. Gardez cet écran ouvert : le quitter ou fermer la page arrête l'exécution."
            stopping={state.stopping}
            onStop={() => void stop()}
            takesFocus
          />
        )}
        {state.status === 'waiting' && runId !== null && (
          <ApprovalStep
            orgId={orgId}
            runId={runId}
            approval={state.approval}
            busy={state.busy}
            refusal={state.refusal}
            onApprove={(documentIds) => void approve(documentIds)}
            onRefuse={() => void refuse()}
            onRetry={retry}
          />
        )}
        {state.status === 'finished' && runId !== null && (
          <WorkflowResult
            organization={organization}
            workflowName={name}
            runId={runId}
            steps={steps}
            final={state.final}
          />
        )}
        {state.status === 'over' && (
          <End action={<Again label="Lancer à nouveau" onClick={onRelaunch} />}>
            {END_MESSAGES[state.how]}
          </End>
        )}
        {state.status === 'failed' && (
          <End alert action={<Again label="Lancer à nouveau" onClick={onRelaunch} />}>
            {failureOf(steps, state)}
          </End>
        )}
        {STEPS_KNOWN[state.status] && <Steps steps={steps} at={at} state={state} />}
      </div>
    </WorkflowFrame>
  )
}

/** The sources shown with the text that waits, or with the result. */
function citationsOf(state: WorkflowRunState): readonly CitedSource[] {
  if (state.status === 'waiting') return state.approval.citations
  return state.status === 'finished' ? state.final.citations : []
}

const STATUS: Readonly<Record<WorkflowRunState['status'], string>> = {
  opening: '',
  unreachable: '',
  unfinished: '', // said by its message
  working: 'Exécution en cours',
  waiting: 'Attend votre accord',
  finished: 'Exécution terminée',
  over: '', // said by its message
  failed: 'Exécution arrêtée',
}

/** Not while the run is read, or cannot be: where it is is not known. A result comes alone. */
const STEPS_KNOWN: Readonly<Record<WorkflowRunState['status'], boolean>> = {
  opening: false,
  unreachable: false,
  unfinished: true,
  working: true,
  waiting: true,
  finished: false,
  over: true,
  failed: true,
}

const END_MESSAGES: Readonly<Record<RunEnd, string>> = {
  refused:
    "Vous avez refusé : l'exécution est arrêtée. Ce qui n'a pas été dépensé vous est rendu.",
  stopped:
    "L'exécution est arrêtée. Aucun résultat n'a été rédigé, et ce qui n'a pas été dépensé vous est rendu.",
  // The same words whatever the cause, which is not told (spec 020, FR-12).
  ended_early:
    "Cette exécution s'est arrêtée avant la fin. Aucun texte n'est gardé, et ce qui n'a pas été dépensé vous est rendu.",
  expired: messageFor('approval_expired'),
  interrupted: "L'exécution a été interrompue. Aucun résultat n'a été rédigé.",
  done: 'Cette exécution est déjà terminée. Son résultat ne peut pas être rouvert.',
  elsewhere: "Cette exécution continue dans une autre page. Son résultat ne s'affichera que là-bas.",
}

/** FR-24: the step that failed is named. A right lost is not a failure: only its message. */
function failureOf(
  steps: readonly WorkflowRunStep[],
  { code, stepIndex }: Extract<WorkflowRunState, { status: 'failed' }>,
): string {
  const message = messageFor(code, { purpose: 'workflow' })
  if (stepIndex === null || !isStepFailure(code)) return message
  return `L'étape ${stepIndex + 1}, ${stepTitle(steps, stepIndex)}, a échoué. ${message}`
}

function isStepFailure(code: string): boolean {
  return code === 'agent_error' || code === 'model_unavailable'
}

function detailsOf(
  steps: readonly WorkflowRunStep[],
  at: number,
  progress: WorkflowProgress | null,
): string[] {
  const place = steps.length === 0 ? [] : [`Étape ${at + 1} sur ${steps.length}`]
  return progress?.block === 'read'
    ? [...place, readCount(progress.documents_read, progress.documents_total)]
    : place
}

/** How a run ends, or why it is not shown: it takes the focus of what is gone. */
function End({
  alert = false,
  action,
  children,
}: {
  alert?: boolean
  action?: ReactNode
  children: ReactNode
}) {
  const text = useArrival<HTMLParagraphElement>()
  return (
    <div className="space-y-4">
      <p
        ref={text}
        role={alert ? 'alert' : 'status'}
        tabIndex={-1}
        className={`text-pretty wrap-anywhere outline-none ${alert ? 'text-danger' : ''}`}
      >
        {children}
      </p>
      {action}
    </div>
  )
}

function Again({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className={BUTTON}>
      {label}
    </button>
  )
}

/** Every step, with where it is: done, at work, still to come (FR-15). */
function Steps({ steps, at, state }: Pick<FollowedRun, 'steps' | 'at' | 'state'>) {
  if (steps.length === 0) return null
  const current = currentLabel(state)
  return (
    <ol aria-label="Étapes" className="border-t border-line">
      {steps.map((step, i) => {
        const label = i < at || current === null ? 'terminée' : i > at ? 'à venir' : current
        const isCurrent = i === at && current !== null
        return (
          <li
            key={i}
            aria-current={isCurrent ? 'step' : undefined}
            className="flex items-baseline gap-3 border-b border-line py-2.5"
          >
            <span className="shrink-0 text-muted">{i + 1}.</span>{' '}
            <span className="min-w-0 flex-1 wrap-anywhere">
              <span className="font-semibold">{BLOCK_LABELS[step.block]}</span> : {step.name}
            </span>{' '}
            <span className={`shrink-0 text-sm ${isCurrent ? 'font-semibold' : 'text-muted'}`}>
              {label}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

/** Where the step `at` is; null when the whole run is done. */
function currentLabel(state: WorkflowRunState): string | null {
  switch (state.status) {
    case 'working':
    case 'unfinished':
      return 'en cours'
    case 'waiting':
      return 'attend votre accord'
    case 'failed':
      return isStepFailure(state.code) ? 'en échec' : 'arrêtée'
    case 'over':
      return state.how === 'done' ? null : state.how === 'elsewhere' ? 'en cours' : 'arrêtée'
    case 'opening':
    case 'unreachable':
    case 'finished': // the steps are not shown
      return 'à venir'
  }
}
