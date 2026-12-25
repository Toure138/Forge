import { type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import type { Owned } from '../../lib/agents'
import type { LaunchPreview, LaunchRequest } from '../../lib/api'
import { messageFor, workflowPartialAccessMessage } from '../../lib/errors'
import { DOCUMENTS_SENTENCES, formatSpending, modelRefLabel } from '../../lib/models'
import { BUTTON, DARK_BUTTON, FIELD } from '../agents/styles'
import type { UsableModelsState } from '../chat/useUsableModels'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { LaunchQuestions } from './LaunchQuestions'
import { StepList } from './StepList'
import { WorkflowFrame } from './WorkflowFrame'
import { answerMistake } from './launchAnswers'
import { useLaunch } from './useLaunch'

interface Props {
  orgId: string
  workflowId: string
  /** Whose it is: the others cannot change it, and are told whom to ask (spec 020, FR-8). */
  owner: Owned
  /** `spending:manage`: what to do about a limit depends on it. */
  canManageSpending: boolean
  /** Launches what was agreed to; throws the refusal of the server. */
  onLaunch: (name: string, launch: LaunchRequest) => Promise<void>
  /** For its owner only. */
  onEdit: () => void
  onClose: () => void
}

/**
 * Before a launch (FR-7, FR-9 to FR-13): the questions, then what will be done, by which model and
 * for how much at most. Nothing is called nor set aside before « Lancer ».
 */
export function WorkflowLaunch({
  orgId,
  workflowId,
  owner,
  canManageSpending,
  onLaunch,
  onEdit,
  onClose,
}: Props) {
  const { screen, models, pendingModel, launching, refusal, answer, chooseModel, launch } =
    useLaunch(orgId, workflowId, onLaunch)
  const [checked, setChecked] = useState(false)
  /** A launch asked for with a wrong answer: counted, to take the focus back to it each time. */
  const [attempts, setAttempts] = useState(0)
  const root = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    if (refusal !== null) root.current?.querySelector<HTMLElement>('[data-failure]')?.focus()
  }, [refusal])
  // The answer to correct, even under a refusal that is still shown.
  useLayoutEffect(() => {
    if (attempts > 0) root.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [attempts])

  const words = (code: string) =>
    messageFor(code, {
      purpose: 'workflow',
      owner,
      spending: refusal?.spending,
      canManageSpending,
    })
  const alert = refusal !== null && (
    <p role="alert" tabIndex={-1} data-failure="" className="text-danger outline-none">
      {words(refusal.code)}
    </p>
  )
  const edit = owner.is_owner && (
    <button type="button" onClick={onEdit} className={BUTTON}>
      Modifier le workflow
    </button>
  )

  if (screen.status !== 'ready') {
    return (
      // Another key: the choice of a model goes away with the focus, which the title takes back.
      <WorkflowFrame
        key={screen.status === 'needs_model' ? 'model' : 'launch'}
        title="Lancer le workflow"
        takesFocus
        onBack={onClose}
      >
        {screen.status === 'loading' ? (
          <p className="text-muted">Préparation du lancement…</p>
        ) : (
          <div ref={root} className="space-y-5">
            <p role="alert" className="text-danger">
              {messageFor(screen.code, { purpose: 'workflow', owner })}
            </p>
            {screen.status === 'needs_model' && (
              <ModelChoice
                state={models}
                value={pendingModel}
                onChange={(id) => void chooseModel(id)}
              />
            )}
            {alert}
            {edit}
          </div>
        )}
      </WorkflowFrame>
    )
  }

  const { preview, answers, outdated } = screen
  const { questions } = preview
  const changed = refusal?.code === 'launch_changed'
  const onAsk = () => {
    if (questions.some((question, i) => answerMistake(question, answers[i]) !== null)) {
      setChecked(true)
      setAttempts((count) => count + 1)
      return
    }
    setChecked(false)
    void launch()
  }

  return (
    <WorkflowFrame
      key="launch"
      title={`Lancer « ${preview.name} »`}
      takesFocus
      onBack={onClose}
    >
      <div ref={root} className="space-y-9">
        {/* What to check again is below: said first. */}
        {changed && alert}
        <LaunchQuestions
          questions={questions}
          answers={answers}
          checked={checked}
          onAnswer={answer}
        />
        <Recap preview={preview}>
          <ModelChoice
            state={models}
            current={preview.model}
            value={pendingModel ?? preview.model.id}
            disabled={launching}
            onChange={(id) => void chooseModel(id)}
          />
        </Recap>
        <div className="space-y-4 border-t border-line pt-6">
          {preview.reads_without_approval && (
            <p className="text-pretty text-warn">
              Les documents trouvés seront lus sans vous montrer leur liste avant.
              {owner.is_owner && ' Pour la vérifier, ajoutez Faire valider avant Lire.'}
            </p>
          )}
          {preview.drive_notice !== null && <DriveNoticeBanner notice={preview.drive_notice} />}
          <p role="status" className="text-pretty">
            {pendingModel === null
              ? `Coût maximal : ${formatSpending(preview.max_cost_usd)}. Il est mis de côté au lancement ; ce qui n'a pas servi vous est rendu.`
              : 'Calcul du coût maximal avec ce modèle…'}
          </p>
          {!changed && alert}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              aria-disabled={launching || pendingModel !== null}
              onClick={onAsk}
              className={`${DARK_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
            >
              {outdated ? 'Actualiser' : `Lancer (${formatSpending(preview.max_cost_usd)} au plus)`}
            </button>
            {edit}
          </div>
        </div>
      </div>
    </WorkflowFrame>
  )
}

/** What the person agrees to (FR-9); the names in it are plain text. */
function Recap({ preview, children }: { preview: LaunchPreview; children: ReactNode }) {
  const { steps, knowledge_bases: bases, total_knowledge_bases: total } = preview
  return (
    <section aria-labelledby="launch-recap" className="space-y-5">
      <h2 id="launch-recap" className="text-xl leading-snug font-bold">
        Ce qui sera fait
      </h2>
      <StepList steps={steps} />
      <div>
        <h3 className="font-semibold">Bases</h3>
        <p className="wrap-anywhere">{bases.map((base) => base.name).join(', ')}</p>
        {bases.length < total && (
          <p className="mt-1 text-sm text-pretty text-warn">
            {workflowPartialAccessMessage({ readable: bases.length, total })}
          </p>
        )}
      </div>
      <div>
        <h3 className="font-semibold">Documents</h3>
        <p>
          {preview.max_documents === 1
            ? '1 document au plus'
            : `${preview.max_documents} documents au plus`}
        </p>
      </div>
      {children}
    </section>
  )
}

interface ModelChoiceProps {
  state: UsableModelsState
  /** The model of what is shown; none when the default cannot be used. */
  current?: LaunchPreview['model']
  /** The model shown as chosen. */
  value: string | null
  disabled?: boolean
  onChange: (modelId: string) => void
}

/** One model for the whole run (FR-13), and who receives the texts. */
function ModelChoice({ state, current, value, disabled, onChange }: ModelChoiceProps) {
  const id = useId()
  const listed = state.status === 'ready' ? state.models : []
  // Kept while the others are read, or if it can no longer be used: never replaced by itself.
  const missing = current !== undefined && !listed.some((model) => model.id === current.id)
  const models = missing ? [current, ...listed] : listed
  const provider = models.find((model) => model.id === value)?.provider

  if (models.length === 0 && state.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code, { purpose: 'workflow' })}
      </p>
    )
  }
  if (models.length === 0) {
    return (
      <p className="text-muted">
        {state.status === 'loading' ? 'Chargement des modèles…' : 'Aucun modèle à proposer.'}
      </p>
    )
  }
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-semibold">
        Modèle
      </label>
      <select
        id={id}
        value={value ?? ''}
        disabled={disabled}
        aria-describedby={`${id}-provider`}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      >
        {value === null && (
          <option value="" disabled>
            Choisissez un modèle
          </option>
        )}
        {models.map((model) => (
          <option key={model.id} value={model.id}>
            {modelRefLabel(model)}
          </option>
        ))}
      </select>
      <p id={`${id}-provider`} className="mt-1.5 text-sm text-pretty text-muted">
        {provider !== undefined && DOCUMENTS_SENTENCES[provider]}
        {state.status === 'error' && ` ${messageFor(state.code)}`}
      </p>
    </div>
  )
}
