import {
  type FormEvent,
  type ReactNode,
  type RefObject,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import {
  type ConfiguredAgentDetail,
  createConfiguredAgent,
  deleteConfiguredAgent,
  updateConfiguredAgent,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { KnowledgeBasePicker } from '../chat/KnowledgeBasePicker'
import { RAG_AGENT } from '../chat/useChat'
import { useUsableModels } from '../chat/useUsableModels'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'
import { AgentPreview } from './AgentPreview'
import { ConfirmBox } from './ConfirmBox'
import { DefaultModelField } from './DefaultModelField'
import { SharingSection } from './SharingSection'
import { UnsavedAgentBox } from './UnsavedAgentBox'
import {
  type AgentDraft,
  DESCRIPTION_MAX,
  EMPTY_DRAFT,
  INSTRUCTIONS_MAX,
  NAME_MAX,
  changesOf,
  draftOf,
} from './agentDraft'
import {
  BUTTON,
  DANGER_BUTTON,
  FIELD,
  FIELD_HINT,
  FIELD_LABEL,
  MAIN_BUTTON,
  ROUND_BUTTON,
  TOGGLE,
  coveredBy,
} from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  orgId: string
  /** Null: a new agent. */
  agent: ConfiguredAgentDetail | null
  ownerName: string
  onChanged: () => void
  onClose: (message?: string) => void
}

type Step = 'presentation' | 'bases' | 'instructions' | 'sharing'

const STEP_LABELS: Readonly<Record<Step, string>> = {
  presentation: 'Présentation',
  bases: 'Bases et modèle',
  instructions: 'Instructions',
  sharing: 'Partage',
}
const CREATION_STEPS: readonly Step[] = ['presentation', 'bases', 'instructions']
const STEPS: readonly Step[] = [...CREATION_STEPS, 'sharing']

/** Why nothing was saved, at the step of its field; no field: above the steps. */
interface Failure {
  field: 'name' | 'bases' | 'model' | null
  message: string
}

/** The field that a refusal of the server is about (plan « Réponses »). */
const FIELD_OF_CODE: Readonly<Record<string, Failure['field']>> = {
  knowledge_base_not_found: 'bases',
  not_a_knowledge_base_member: 'bases',
  knowledge_bases_required: 'bases', // more than the operator allows
  model_not_allowed: 'model',
}

const COUNT = new Intl.NumberFormat('fr-FR')
/** « 10 sur 4 000 », with plain spaces. */
function counter(length: number, max: number): string {
  return `${COUNT.format(length)} sur ${COUNT.format(max)}`.replace(/\s/g, ' ')
}

/**
 * The form of an agent (spec 009, P6): three steps that keep what is typed, sent once, by the
 * button of the header; then, for an agent that exists, its sharing, which acts at once. A refusal
 * goes back to the step of its field. Leaving changes that are not saved is confirmed first.
 */
export function AgentForm({ orgId, agent, ownerName, onChanged, onClose }: Props) {
  const [saved, setSaved] = useState(agent)
  const [draft, setDraft] = useState<AgentDraft>(agent === null ? EMPTY_DRAFT : draftOf(agent))
  const [step, setStep] = useState<Step>('presentation')
  const [failure, setFailure] = useState<Failure | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const bases = useKnowledgeBases(orgId)
  const stepRefs = useRef(new Map<Step, HTMLButtonElement>())
  const nameRef = useRef<HTMLInputElement>(null)

  const changes = changesOf(saved === null ? EMPTY_DRAFT : draftOf(saved), draft)
  const dirty = Object.keys(changes).length > 0
  useLeaveGuard(dirty)

  // The bases plugged, or chosen, that are not in my list: I can read them no longer (FR-19).
  const mine = bases.state.status === 'ready' ? bases.state.bases.map((b) => b.id) : null
  const plugged = saved?.knowledge_bases.map((b) => b.id) ?? []
  const unreadable =
    mine === null
      ? []
      : [...new Set([...plugged, ...draft.knowledgeBaseIds])].filter((id) => !mine.includes(id))
  // The server refuses the whole question for one base I cannot read: never sent to it.
  const usable = useUsableModels(
    orgId,
    { kind: 'builtin', name: RAG_AGENT },
    draft.knowledgeBaseIds.filter((id) => mine?.includes(id)),
  ).state
  const startModel = draft.defaultModelId ?? (usable.status === 'ready' ? usable.defaultModelId : null)
  const modelName =
    (usable.status === 'ready' && usable.models.find((m) => m.id === startModel)?.display_name) ||
    null

  /** What to focus once it is shown: the name, or the button of a step. */
  const [focusOn, setFocusOn] = useState<{ target: 'name' | Step }>({ target: 'name' })
  useEffect(() => {
    if (focusOn.target === 'name') nameRef.current?.focus()
    else stepRefs.current.get(focusOn.target)?.focus()
  }, [focusOn])

  const steps = saved === null ? CREATION_STEPS : STEPS
  const index = steps.indexOf(step)
  const goTo = (next: Step) => {
    setStep(next)
    setFocusOn({ target: next })
  }
  const edit = (patch: Partial<AgentDraft>) => {
    setDraft((current) => ({ ...current, ...patch }))
    setFailure(null)
    setNotice(null)
  }
  const fail = (next: Failure) => {
    setFailure(next)
    setNotice(null)
    if (next.field === 'name') {
      setStep('presentation')
      setFocusOn({ target: 'name' })
    } else if (next.field !== null) goTo('bases')
  }

  const onSave = async () => {
    if (busy) return
    if (draft.name.trim() === '') {
      return fail({ field: 'name', message: 'Donnez un nom à cet agent.' })
    }
    if (draft.knowledgeBaseIds.length === 0) {
      return fail({ field: 'bases', message: 'Choisissez au moins une base.' })
    }
    setBusy(true)
    setFailure(null)
    setNotice(null)
    try {
      if (saved === null) {
        const created = await createConfiguredAgent(orgId, {
          kind: 'rag',
          name: draft.name.trim(),
          description: draft.description.trim(),
          instructions: draft.instructions.trim(),
          default_model_id: draft.defaultModelId,
          knowledge_base_ids: draft.knowledgeBaseIds,
        })
        setSaved(created)
        setDraft(draftOf(created))
        setNotice("Agent créé. Vous seul pouvez l'utiliser pour l'instant.")
        goTo('sharing') // its step exists from now on
      } else {
        const updated = await updateConfiguredAgent(orgId, saved.id, changes)
        setSaved(updated)
        setDraft(draftOf(updated))
        setNotice('Enregistré. Valable dès le prochain message.')
      }
      onChanged()
    } catch (error) {
      const code = codeOf(error)
      fail({ field: FIELD_OF_CODE[code] ?? null, message: messageFor(code) })
      if (FIELD_OF_CODE[code] === 'bases') void bases.reload()
      if (code === 'agent_not_found') onChanged()
    } finally {
      setBusy(false)
    }
  }

  const title = draft.name.trim() || (saved === null ? 'Nouvel agent' : 'Agent sans nom')
  const status =
    notice !== null && !dirty
      ? notice
      : dirty && saved !== null
        ? 'Modifications non enregistrées'
        : saved === null
          ? 'Privé tant que vous ne le partagez pas'
          : sharingLabel(saved)
  const error = (field: Failure['field']): ReactNode =>
    failure !== null &&
    failure.field === field && (
      <p role="alert" className="mt-1.5 text-sm text-danger">
        {failure.message}
      </p>
    )

  return (
    <div className="relative isolate flex h-full flex-col split:[--source:46%]">
      {/* On a phone, what the form says of its state goes under the name and the buttons. */}
      <PageHeader className={`mr-(--source,0px) gap-y-1.5 max-split:flex-wrap ${coveredBy(previewOpen)}`}>
        <button
          type="button"
          aria-label="Retour aux agents"
          onClick={() => (dirty ? setLeaving(true) : onClose())}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <div className="min-w-0 flex-1 max-split:contents">
          <h1 className="min-w-0 truncate text-xl leading-tight font-bold max-split:flex-1">
            {title}
          </h1>
          <p
            role="status"
            className="text-sm text-muted max-split:order-last max-split:basis-full split:truncate"
          >
            {status}
          </p>
        </div>
        <button
          type="button"
          disabled={saved !== null && !dirty}
          aria-disabled={busy}
          onClick={() => void onSave()}
          className={MAIN_BUTTON}
        >
          {saved === null ? 'Créer' : 'Enregistrer'}
        </button>
      </PageHeader>
      <div
        className={`mr-(--source,0px) min-h-0 flex-1 overflow-y-auto ${coveredBy(previewOpen)}`}
      >
        <div className="mx-auto max-w-180 px-4 pt-3.5 pb-10 split:px-7">
          {leaving && (
            <div className="mb-4">
              <UnsavedAgentBox onStay={() => setLeaving(false)} onLeave={() => onClose()} />
            </div>
          )}
          <div
            role="group"
            aria-label="Étapes"
            className="mb-7 flex flex-wrap gap-x-2.5 border-b border-line split:gap-x-6"
          >
            {steps.map((id, i) => (
              <button
                key={id}
                ref={(el) => {
                  if (el === null) stepRefs.current.delete(id)
                  else stepRefs.current.set(id, el)
                }}
                type="button"
                aria-pressed={id === step}
                onClick={() => setStep(id)}
                className={`${TOGGLE} max-split:text-[0.8125rem]`}
              >
                {saved === null ? `${i + 1}. ${STEP_LABELS[id]}` : STEP_LABELS[id]}
              </button>
            ))}
          </div>
          {failure !== null && failure.field === null && <div className="mb-6">{error(null)}</div>}
          <form
            noValidate
            onSubmit={(e: FormEvent) => {
              e.preventDefault()
              if (index < steps.length - 1) goTo(steps[index + 1])
            }}
          >
            {/* What is typed while saving would be replaced by the answer. */}
            <fieldset disabled={busy} className="min-w-0">
              {step === 'presentation' && (
                <Presentation
                  draft={draft}
                  onEdit={edit}
                  nameRef={nameRef}
                  error={error('name')}
                  invalid={failure?.field === 'name'}
                />
              )}
              {step === 'bases' && (
                <div className="space-y-8">
                  <div>
                    <KnowledgeBasePicker
                      purpose="agent"
                      state={bases.state}
                      selected={draft.knowledgeBaseIds}
                      unreadable={unreadable}
                      onChange={(knowledgeBaseIds) => edit({ knowledgeBaseIds })}
                    />
                    {error('bases')}
                  </div>
                  <div>
                    <DefaultModelField
                      state={usable}
                      value={draft.defaultModelId}
                      onChange={(defaultModelId) => edit({ defaultModelId })}
                    />
                    {error('model')}
                  </div>
                </div>
              )}
              {step === 'instructions' && <Instructions draft={draft} onEdit={edit} />}
            </fieldset>
            {step !== 'sharing' && (
              <StepButtons
                onPrevious={index === 0 ? null : () => goTo(steps[index - 1])}
                hasNext={index < steps.length - 1}
                onPreview={() => setPreviewOpen(true)}
              />
            )}
          </form>
          {step === 'sharing' && saved !== null && (
            <>
              <SharingSection
                orgId={orgId}
                agent={saved}
                onChange={(shared) => {
                  setSaved((current) => (current === null ? null : { ...current, ...shared }))
                  setNotice(null)
                  onChanged()
                }}
              />
              <StepButtons
                onPrevious={() => goTo(steps[index - 1])}
                hasNext={false}
                onPreview={() => setPreviewOpen(true)}
              />
            </>
          )}
          {step === 'presentation' && saved !== null && (
            <Deletion orgId={orgId} agent={saved} onDeleted={onClose} />
          )}
        </div>
      </div>
      <AgentPreview
        name={title}
        description={draft.description.trim()}
        ownerName={ownerName}
        bases={draft.knowledgeBaseIds.length}
        modelName={modelName}
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
      />
    </div>
  )
}

/** « Partagé avec 2 personnes »: who may use the agent now. */
function sharingLabel({ shared_with_organization, shares }: ConfiguredAgentDetail): string {
  const people = `${shares.length} personne${shares.length > 1 ? 's' : ''}`
  if (shared_with_organization) {
    return shares.length === 0
      ? "Partagé avec toute l'organisation"
      : `Partagé avec toute l'organisation et ${people}`
  }
  return shares.length === 0 ? 'Privé' : `Partagé avec ${people}`
}

interface StepProps {
  draft: AgentDraft
  onEdit: (patch: Partial<AgentDraft>) => void
}

function Presentation({
  draft,
  onEdit,
  nameRef,
  error,
  invalid,
}: StepProps & {
  nameRef: RefObject<HTMLInputElement | null>
  error: ReactNode
  invalid: boolean
}) {
  const id = useId()
  return (
    <div className="space-y-6">
      <div>
        <label htmlFor={`${id}-name`} className={FIELD_LABEL}>
          Nom
          <span className={FIELD_HINT}>{counter(draft.name.length, NAME_MAX)}</span>
        </label>
        <input
          ref={nameRef}
          id={`${id}-name`}
          type="text"
          autoComplete="off"
          maxLength={NAME_MAX}
          value={draft.name}
          aria-invalid={invalid}
          onChange={(e) => onEdit({ name: e.target.value })}
          className={FIELD}
        />
        {error}
      </div>
      <div>
        <label htmlFor={`${id}-description`} className={FIELD_LABEL}>
          Description
          <span className={FIELD_HINT}>Facultative</span>
        </label>
        <textarea
          id={`${id}-description`}
          rows={3}
          maxLength={DESCRIPTION_MAX}
          value={draft.description}
          onChange={(e) => onEdit({ description: e.target.value })}
          className={`${FIELD} resize-y`}
        />
      </div>
    </div>
  )
}

function Instructions({ draft, onEdit }: StepProps) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        Instructions
        <span className={FIELD_HINT}>{counter(draft.instructions.length, INSTRUCTIONS_MAX)}</span>
      </label>
      <textarea
        id={id}
        rows={12}
        maxLength={INSTRUCTIONS_MAX}
        value={draft.instructions}
        aria-describedby={`${id}-hint`}
        onChange={(e) => onEdit({ instructions: e.target.value })}
        className={`${FIELD} resize-y leading-relaxed`}
      />
      <p id={`${id}-hint`} className="mt-2.5 text-sm text-pretty text-muted">
        Facultatives. Elles règlent le ton et la forme des réponses. N'écrivez rien de secret ici :
        un modèle peut répéter ses instructions.
      </p>
    </div>
  )
}

/** Without « Suivant », a last step has no submit button: Enter sends nothing. */
function StepButtons({
  onPrevious,
  hasNext,
  onPreview,
}: {
  onPrevious: (() => void) | null
  hasNext: boolean
  onPreview: () => void
}) {
  return (
    <div className="mt-8 flex items-center gap-3">
      {onPrevious !== null && (
        <button type="button" onClick={onPrevious} className={BUTTON}>
          Précédent
        </button>
      )}
      <button type="button" onClick={onPreview} className={`${BUTTON} mx-auto split:hidden`}>
        Aperçu
      </button>
      {hasNext && (
        <button type="submit" className={`${BUTTON} split:ml-auto`}>
          Suivant
        </button>
      )}
    </div>
  )
}

function Deletion({
  orgId,
  agent,
  onDeleted,
}: {
  orgId: string
  agent: ConfiguredAgentDetail
  onDeleted: (message: string) => void
}) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await deleteConfiguredAgent(orgId, agent.id)
      onDeleted(`« ${agent.name} » est supprimé.`)
    } catch (err) {
      setError(messageFor(codeOf(err)))
      setBusy(false)
    }
  }

  return (
    <div className="mt-14 border-t border-line pt-5.5">
      <button
        type="button"
        hidden={asking}
        onClick={() => setAsking(true)}
        className={DANGER_BUTTON}
      >
        Supprimer l'agent
      </button>
      {asking && (
        <ConfirmBox
          title={`Supprimer « ${agent.name} » ?`}
          confirmLabel="Supprimer"
          cancelLabel="Garder"
          busy={busy}
          onConfirm={() => void remove()}
          onCancel={() => setAsking(false)}
        >
          Plus personne ne pourra continuer ses conversations. C'est définitif.
        </ConfirmBox>
      )}
      {error !== null && (
        <p role="alert" className="mt-2 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
