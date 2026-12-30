import { type ReactNode, useLayoutEffect, useRef, useState } from 'react'
import type { Owned } from '../../lib/agents'
import type { LaunchPreview, LaunchRequest } from '../../lib/api'
import { CALENDAR_PERIODS, PERSONAL_SOURCES } from '../../lib/personalSources'
import { messageFor, workflowPartialAccessMessage } from '../../lib/errors'
import { formatSpending, modelRefLabel } from '../../lib/models'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { LaunchQuestions } from './LaunchQuestions'
import { ModelChoice } from './ModelChoice'
import { StepList } from './StepList'
import { WorkflowFrame } from './WorkflowFrame'
import { answerMistake } from './launchAnswers'
import { useLaunch } from './useLaunch'
import { useGoogleAuthorization } from './useGoogleAuthorization'

interface Props {
  orgId: string
  workflowId: string
  /** Whose it is: the others cannot change it, and are told whom to ask (spec 020, FR-8). */
  owner: Owned
  /** Answers to start with, in the order of the questions (spec 040); null: none. */
  given?: readonly (string | null)[]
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
  given,
  canManageSpending,
  onLaunch,
  onEdit,
  onClose,
}: Props) {
  const { screen, models, pendingModel, launching, refusal, answer, chooseModel, launch, refreshAuthorization } =
    useLaunch(orgId, workflowId, onLaunch, given)
  const source = screen.status === 'ready' ? personalOf(screen.preview)?.source : undefined
  const authorization = useGoogleAuthorization(source ?? 'mail', () => void refreshAuthorization())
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
  const personal = personalOf(preview)
  const unauthorized = personal !== null && personal.authorization !== 'active'
  const onAsk = () => {
    if (unauthorized) return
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
        {personal !== null && (
          <section aria-labelledby="personal-launch-title" className="space-y-3 rounded-lg border border-line p-4">
            <h2 id="personal-launch-title" className="text-xl font-bold">{personal.title}</h2>
            <p>{personal.scope}</p>
            <p>Mots à chercher : {personal.words || 'aucun filtre de mots'}</p>
            {personal.question_indexes.length > 0 && (
              <p>Réponses ajoutées : {personal.question_indexes.map(index => questions[index]?.text).join(', ')}</p>
            )}
            <p>Vous verrez la liste avant toute lecture. Seuls les {PERSONAL_SOURCES[personal.source].many} que vous gardez seront lus.</p>
            <p>Modèle : {modelRefLabel(preview.model)}. {personal.level === 'confidential' ? 'Niveau confidentiel.' : 'Niveau standard.'}</p>
            {unauthorized && (
              <div className="space-y-3">
                <p>{personal.promise}</p>
                {personal.authorization === 'reconnect_required' && <p>Votre autorisation est à renouveler.</p>}
                <button type="button" className={BUTTON} onClick={() => void authorization.start()}
                  disabled={authorization.state.status === 'starting' || authorization.state.status === 'waiting'}>
                  {PERSONAL_SOURCES[personal.source].authorize}
                </button>
                {authorization.state.status === 'waiting' && (
                  <div role="status">
                    Autorisation en attente.
                    {authorization.state.blocked && <a href={PERSONAL_SOURCES[personal.source].authorizeUrl} target="_blank" rel="noreferrer">Ouvrir Google</a>}
                    <button type="button" className={BUTTON} onClick={authorization.cancel}>Annuler</button>
                  </div>
                )}
                {authorization.state.status === 'expired' && <p role="alert">L'autorisation a expiré. Réessayez.</p>}
                {authorization.state.status === 'failed' && <p role="alert">{messageFor(authorization.state.code)}</p>}
              </div>
            )}
          </section>
        )}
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
              aria-disabled={launching || pendingModel !== null || unauthorized}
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

/** The source of mine that the launch searches, in words; null for bases. */
function personalOf({ mail, calendar }: LaunchPreview) {
  if (mail !== null) {
    return {
      ...mail,
      source: 'mail' as const,
      title: 'Vos courriels',
      scope: `Courriels reçus depuis ${mail.days} jours. Jusqu'à ${mail.max_emails} courriels.`,
      promise:
        "Forge demande un accès en lecture seule. Il ne modifie ni n'envoie vos courriels et ne lit pas leurs pièces jointes.",
    }
  }
  if (calendar === null) return null
  return {
    ...calendar,
    source: 'calendar' as const,
    title: 'Votre agenda',
    scope: `${CALENDAR_PERIODS[calendar.period]}. Jusqu'à ${calendar.max_events} événements.`,
    promise:
      'Forge demande un accès en lecture seule à votre agenda principal. Il ne crée, ne modifie et ne supprime aucun événement.',
  }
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
      {personalOf(preview) === null && <div>
        <h3 className="font-semibold">Bases</h3>
        <p className="wrap-anywhere">{bases.map((base) => base.name).join(', ')}</p>
        {bases.length < total && (
          <p className="mt-1 text-sm text-pretty text-warn">
            {workflowPartialAccessMessage({ readable: bases.length, total })}
          </p>
        )}
      </div>}
      {personalOf(preview) === null && <div>
        <h3 className="font-semibold">Documents</h3>
        <p>
          {preview.max_documents === 1
            ? '1 document au plus'
            : `${preview.max_documents} documents au plus`}
        </p>
      </div>}
      {children}
    </section>
  )
}
