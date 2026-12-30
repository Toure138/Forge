import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Owned } from '../../lib/agents'
import {
  type MethodLaunch as Launch,
  type VariableKind,
  launchMethod,
  previewMethodLaunch,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { CAPABILITY_LABELS } from '../../lib/missions'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { codeOf } from '../agents/useConfiguredAgents'
import { type Refusal, refusalOf } from '../chat/refusal'
import { ModelChoice } from '../workflows/ModelChoice'
import { TextField } from '../workflows/TextField'
import { WorkflowFrame } from '../workflows/WorkflowFrame'
import { MethodSteps } from './MethodSteps'
import { MAX } from './methodForm'
import { missingBasesMessage } from './methodWords'

interface Props {
  orgId: string
  methodId: string
  /** Only its owner may change it. */
  owner: Owned
  /** Answers to start with, in the order of the questions; null: none. */
  given?: readonly (string | null)[]
  canManageSpending: boolean
  /** The plan waits for its approval in this conversation. */
  onLaunched: (conversationId: string) => void
  onEdit: () => void
  onClose: () => void
}

type Screen =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; launch: Launch }

const MAX_ANSWER: Readonly<Record<VariableKind, number>> = {
  text: MAX.answer,
  addresses: MAX.addressesAnswer,
}

/**
 * Before the launch of a method (FR-7, FR-10): its questions and the model. Nothing is called: the
 * answers give a plan, that is approved with its cost in a new conversation.
 */
export function MethodLaunch({
  orgId,
  methodId,
  owner,
  given,
  canManageSpending,
  onLaunched,
  onEdit,
  onClose,
}: Props) {
  const [screen, setScreen] = useState<Screen>({ status: 'loading' })
  const [first] = useState(given)
  const [answers, setAnswers] = useState<string[]>([])
  const [chosen, setChosen] = useState<string | null>(null)
  const [checked, setChecked] = useState(false)
  /** Counted, to take the focus back to the answer to correct each time. */
  const [attempts, setAttempts] = useState(0)
  const [refused, setRefused] = useState<Refusal | null>(null)
  const [busy, setBusy] = useState(false)
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let mounted = true
    previewMethodLaunch(orgId, methodId).then(
      (launch) => {
        if (!mounted) return
        setAnswers(launch.questions.map((_, i) => first?.[i] ?? ''))
        setScreen({ status: 'ready', launch })
      },
      (error: unknown) => mounted && setScreen({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, methodId, first])
  useLayoutEffect(() => {
    if (attempts > 0) root.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [attempts])
  useLayoutEffect(() => {
    if (refused !== null) root.current?.querySelector<HTMLElement>('[data-refusal]')?.focus()
  }, [refused])

  const edit = owner.is_owner && (
    <button type="button" onClick={onEdit} className={BUTTON}>
      Modifier la méthode
    </button>
  )
  if (screen.status !== 'ready') {
    return (
      <WorkflowFrame title="Lancer la méthode" takesFocus onBack={onClose}>
        {screen.status === 'loading' ? (
          <p className="text-muted">Préparation du lancement…</p>
        ) : (
          <p role="alert" className="text-danger">
            {messageFor(screen.code, { purpose: 'method' })}
          </p>
        )}
      </WorkflowFrame>
    )
  }

  const { launch } = screen
  const { questions, models: usable, knowledge_bases: bases } = launch
  const hasBases = bases.length >= launch.total_knowledge_bases
  const missing = launch.missing_capabilities.map((capability) =>
    capability === 'emails' ? 'Envoyer des courriels' : CAPABILITY_LABELS[capability],
  )
  const possible = hasBases && missing.length === 0
  const model = chosen ?? usable.default_model_id

  const start = async () => {
    if (busy) return
    if (answers.some((answer) => answer.trim() === '')) {
      setChecked(true)
      setAttempts((count) => count + 1)
      return
    }
    if (model === null) {
      setRefused({ code: 'default_model_unavailable' })
      return
    }
    setBusy(true)
    setRefused(null)
    try {
      const { conversation_id } = await launchMethod(orgId, methodId, {
        answers: answers.map((answer) => answer.trim()),
        model_id: model,
      })
      onLaunched(conversation_id)
    } catch (error) {
      setRefused(refusalOf(error, 'unknown'))
      setBusy(false)
    }
  }

  return (
    <WorkflowFrame title={`Lancer « ${launch.name} »`} takesFocus onBack={onClose}>
      <div ref={root} className="space-y-9">
        {possible && questions.length > 0 && (
          <section aria-labelledby="method-questions" className="space-y-6">
            <h2 id="method-questions" className="text-xl leading-snug font-bold">
              Vos réponses
            </h2>
            {questions.map((question, i) => (
              <TextField
                // Two questions may have the same words.
                key={i}
                label={question.text}
                value={answers[i]}
                max={MAX_ANSWER[question.kind]}
                rows={question.kind === 'addresses' ? 3 : undefined}
                hint={question.kind === 'addresses' ? 'Une ou plusieurs adresses https' : undefined}
                error={
                  checked && answers[i].trim() === '' ? 'Répondez à cette question.' : null
                }
                onChange={(answer) => setAnswers(answers.with(i, answer))}
              />
            ))}
          </section>
        )}
        <section aria-labelledby="method-tasks" className="space-y-5">
          <h2 id="method-tasks" className="text-xl leading-snug font-bold">
            Ce qui sera fait
          </h2>
          <MethodSteps steps={launch.steps} />
          {bases.length > 0 && (
            <div>
              <h3 className="font-semibold">Bases</h3>
              <p className="wrap-anywhere">{bases.map((base) => base.name).join(', ')}</p>
            </div>
          )}
          {possible && (
            <ModelChoice
              purpose="method"
              state={{
                status: 'ready',
                models: usable.models,
                defaultModelId: usable.default_model_id,
                confidentialScope: usable.confidential_scope,
                notPermittedForConfidential: usable.not_permitted_for_confidential,
              }}
              value={model}
              disabled={busy}
              onChange={(id) => {
                setChosen(id)
                setRefused(null)
              }}
            />
          )}
        </section>
        <div className="space-y-4 border-t border-line pt-6">
          {!hasBases && (
            <p className="text-pretty text-warn">
              {missingBasesMessage(bases.length, launch.total_knowledge_bases)}
            </p>
          )}
          {missing.length > 0 && (
            <p className="text-pretty text-warn">Non disponible ici : {missing.join(', ')}.</p>
          )}
          {refused !== null && (
            <p role="alert" tabIndex={-1} data-refusal="" className="text-danger outline-none">
              {messageFor(refused.code, {
                purpose: 'method',
                spending: refused.spending,
                canManageSpending,
              })}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {possible && (
              <button
                type="button"
                aria-disabled={busy}
                onClick={() => void start()}
                className={`${DARK_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
              >
                Préparer la mission
              </button>
            )}
            {edit}
          </div>
        </div>
      </div>
    </WorkflowFrame>
  )
}
