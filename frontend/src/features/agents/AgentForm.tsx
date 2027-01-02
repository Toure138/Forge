import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import {
  type ConfiguredAgentDetail,
  createConfiguredAgent,
  deleteConfiguredAgent,
  discardConfiguredAgentDraft,
  duplicateConfiguredAgent,
  getConfiguredAgent,
  publishConfiguredAgent,
  restoreConfiguredAgentVersion,
  saveConfiguredAgentDraft,
} from '../../lib/api'
import { leftOutMessage, sharingLabel } from '../../lib/agents'
import { messageFor } from '../../lib/errors'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { KnowledgeBasePicker } from '../chat/KnowledgeBasePicker'
import { RAG_AGENT } from '../chat/useChat'
import { useUsableModels } from '../chat/useUsableModels'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'
import { Instructions, Presentation, StepButtons } from './AgentFormSteps'
import { AgentPreview } from './AgentPreview'
import { AgentSharing } from './AgentSharing'
import { AgentTrial } from './AgentTrial'
import { AgentVersions } from './AgentVersions'
import { ConfirmBox } from './ConfirmBox'
import { DefaultModelField } from './DefaultModelField'
import { Deletion } from './Deletion'
import { MENU_CHOICE, PopMenu } from './PopMenu'
import { UnsavedAgentBox } from './UnsavedAgentBox'
import {
  type AgentDraft,
  EMPTY_DRAFT,
  contentOf,
  differs,
  draftOf,
  sentBy,
  stateOf,
} from './agentDraft'
import { BUTTON, MAIN_BUTTON, ROUND_BUTTON, TOGGLE, coveredBy } from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  orgId: string
  /** Null: a new agent. */
  agent: ConfiguredAgentDetail | null
  /** Of a new agent, asked for in a discussion with « Forge » (spec 040). */
  instructions?: string
  ownerName: string
  /** Mine in the organization: what a trial may do. */
  permissions: readonly string[]
  onChanged: () => void
  onClose: (message?: string) => void
  onChat: (agentId: string) => void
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
  field: 'name' | 'questions' | 'bases' | 'model' | null
  message: string
  /** What is shown is no longer what the server has: it is to be read again (spec 015, FR-6). */
  isStale?: boolean
}

const STALE: readonly string[] = ['draft_changed', 'draft_not_found']

/** The field that a refusal of the server is about (plan « Réponses »). */
const FIELD_OF_CODE: Readonly<Record<string, Failure['field']>> = {
  knowledge_base_not_found: 'bases',
  not_a_knowledge_base_member: 'bases',
  knowledge_bases_required: 'bases', // more than the operator allows
  model_not_allowed: 'model',
}

/**
 * The form of an agent (spec 009, P6): three steps that keep what is typed, sent once, by the
 * button of the header; then, for an agent that exists, its sharing, which acts at once. A refusal
 * goes back to the step of its field. Leaving changes that are not saved is confirmed first.
 *
 * Spec 015: « Enregistrer » keeps a draft that nobody else sees, « Publier » gives it to everyone.
 * Publishing, or trying, first saves what is typed.
 */
export function AgentForm({
  orgId,
  agent,
  instructions = '',
  ownerName,
  permissions,
  onChanged,
  onClose,
  onChat,
}: Props) {
  const [saved, setSaved] = useState(agent)
  const [draft, setDraft] = useState<AgentDraft>(
    agent === null ? { ...EMPTY_DRAFT, instructions } : draftOf(agent),
  )
  const [step, setStep] = useState<Step>('presentation')
  const [failure, setFailure] = useState<Failure | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState<'leave' | 'discard' | null>(null)
  const [view, setView] = useState<'form' | 'trial' | 'versions'>('form')
  const [previewOpen, setPreviewOpen] = useState(false)
  const bases = useKnowledgeBases(orgId)
  const stepRefs = useRef(new Map<Step, HTMLButtonElement>())
  const nameRef = useRef<HTMLInputElement>(null)
  const titleRef = useRef<HTMLHeadingElement>(null)

  const dirty = differs(saved === null ? EMPTY_DRAFT : draftOf(saved), draft)
  useLeaveGuard(dirty)

  // The bases plugged, or chosen, that are not in my list: I can read them no longer (FR-19).
  const mine = bases.state.status === 'ready' ? bases.state.bases.map((b) => b.id) : null
  const plugged = saved === null ? [] : contentOf(saved).knowledge_bases.map((b) => b.id)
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
  const nameOfModel = (id: string | null) =>
    (usable.status === 'ready' && usable.models.find((m) => m.id === id)?.display_name) || null

  /** What to focus once it is shown: the name, the title, or the button of a step. */
  const [focusOn, setFocusOn] = useState<{ target: 'name' | 'title' | Step }>({ target: 'name' })
  useEffect(() => {
    if (focusOn.target === 'name') nameRef.current?.focus()
    else if (focusOn.target === 'title') titleRef.current?.focus()
    else stepRefs.current.get(focusOn.target)?.focus()
  }, [focusOn])

  const steps = saved === null ? CREATION_STEPS : STEPS
  const index = steps.indexOf(step)
  /** How many times the menu asked to delete it. */
  const [deletions, setDeletions] = useState(0)
  const goTo = (next: Step) => {
    setDeletions(0)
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
    } else if (next.field === 'questions') goTo('presentation')
    else if (next.field !== null) goTo('bases')
  }
  const backToForm = () => {
    setView('form')
    setFocusOn({ target: 'title' })
  }
  const show = (current: ConfiguredAgentDetail) => {
    setSaved(current)
    setDraft(draftOf(current))
    onChanged()
  }

  /** What the server would refuse anyway, told at once. */
  const problem = (): Failure | null => {
    if (draft.name.trim() === '') return { field: 'name', message: 'Donnez un nom à cet assistant.' }
    const questions = sentBy(draft).suggested_questions
    if (new Set(questions).size < questions.length) {
      return { field: 'questions', message: 'Deux questions sont identiques.' }
    }
    return null
  }

  /** One action at a time; it says what it did. */
  const run = async (action: () => Promise<string | null>) => {
    if (busy) return
    setBusy(true)
    setFailure(null)
    setNotice(null)
    try {
      setNotice(await action())
    } catch (error) {
      const code = codeOf(error)
      const field = FIELD_OF_CODE[code] ?? null
      fail({ field, message: messageFor(code), isStale: STALE.includes(code) })
      if (field === 'bases') void bases.reload()
      if (code === 'agent_not_found') onChanged()
    } finally {
      setBusy(false)
    }
  }

  /** `then` acts on the draft as it is on the screen, once saved if it was not. */
  const saveThen = (then: (current: ConfiguredAgentDetail) => Promise<string | null>) => {
    const found = problem()
    if (found !== null) return fail(found)
    void run(async () => {
      if (saved === null) return null
      if (!dirty) return then(saved)
      const current = await saveConfiguredAgentDraft(orgId, saved.id, {
        ...stateOf(saved),
        ...sentBy(draft),
      })
      show(current)
      return then(current)
    })
  }

  const onCreate = () => {
    const found = problem()
    if (found !== null) return fail(found)
    void run(async () => {
      show(await createConfiguredAgent(orgId, { kind: 'rag', ...sentBy(draft) }))
      goTo('sharing') // its step exists from now on
      return "Assistant créé. Vous seul pouvez l'utiliser pour l'instant."
    })
  }

  const onPublish = () =>
    saveThen(async (current) => {
      const published = await publishConfiguredAgent(orgId, current.id, stateOf(current))
      show(published)
      return `Version ${published.version} publiée.`
    })

  const readAgain = async (id: string) => {
    show(await getConfiguredAgent(orgId, id))
    setFocusOn({ target: 'title' })
  }

  const onDuplicate = (id: string) =>
    void run(async () => {
      const copy = await duplicateConfiguredAgent(orgId, id)
      const said = [
        `« ${copy.agent.name} » est créé.`,
        leftOutMessage(copy.left_out),
        copy.default_model_dropped ? "Le modèle par défaut n'a pas été repris." : null,
      ]
      const message = said.filter((part) => part !== null).join(' ')
      onChanged()
      if (dirty) return message // leaving would lose what is typed
      onClose(message)
      return null
    })

  if (view === 'trial' && saved !== null && saved.draft !== null) {
    return (
      <AgentTrial
        orgId={orgId}
        agentId={saved.id}
        draft={saved.draft}
        permissions={permissions}
        onBack={backToForm}
      />
    )
  }
  if (view === 'versions' && saved !== null) {
    return (
      <AgentVersions
        orgId={orgId}
        agent={saved}
        hasUnsaved={dirty}
        modelLabel={(id) => nameOfModel(id) ?? id}
        onBack={backToForm}
        onRestore={(number) => {
          backToForm()
          void run(async () => {
            const { agent: current, left_out } = await restoreConfiguredAgentVersion(
              orgId,
              saved.id,
              number,
              stateOf(saved),
            )
            show(current)
            const taken = `Version ${number} reprise dans votre brouillon.`
            return [taken, leftOutMessage(left_out)].filter((part) => part !== null).join(' ')
          })
        }}
      />
    )
  }

  const title = draft.name.trim() || (saved === null ? 'Nouvel assistant' : 'Assistant sans nom')
  const hasDraft = saved !== null && saved.draft !== null
  const states = [
    hasDraft && 'Brouillon non publié',
    dirty && saved !== null && 'modifications non enregistrées',
  ].filter((state) => state !== false)
  const status =
    states.length > 0
      ? states.join(', ').replace(/^m/, 'M')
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
  const menu = saved !== null && (
    <PopMenu
      button={<Icon name="more" className="size-5" />}
      buttonLabel="Autres actions"
      buttonClass={ROUND_BUTTON}
      label="Autres actions"
    >
      {(choose) => (
        <>
          {/* Without a base, it works on files, that a trial does not take. */}
          {(hasDraft || dirty) && draft.knowledgeBaseIds.length > 0 && (
            <button
              type="button"
              onClick={choose(() =>
                saveThen(async () => {
                  setView('trial')
                  return null
                }),
              )}
              className={MENU_CHOICE}
            >
              Essayer le brouillon
            </button>
          )}
          <button
            type="button"
            onClick={choose(() => {
              setNotice(null)
              setView('versions')
            })}
            className={MENU_CHOICE}
          >
            Versions
          </button>
          <button
            type="button"
            onClick={choose(() => onDuplicate(saved.id))}
            className={MENU_CHOICE}
          >
            Dupliquer
          </button>
          {hasDraft && (
            <button
              type="button"
              onClick={choose(() => setAsking('discard'))}
              className={`${MENU_CHOICE} text-warn`}
            >
              Abandonner le brouillon
            </button>
          )}
          <button
            type="button"
            onClick={choose(() => {
              setDeletions((n) => n + 1)
              setStep('presentation')
            })}
            className={`${MENU_CHOICE} text-danger`}
          >
            Supprimer
          </button>
        </>
      )}
    </PopMenu>
  )

  return (
    <div className="relative isolate flex h-full flex-col split:[--source:46%]">
      {/* On a phone, what the form says of its state goes under the name and the buttons. */}
      <PageHeader className={`mr-(--source,0px) gap-y-1.5 max-split:flex-wrap ${coveredBy(previewOpen)}`}>
        <button
          type="button"
          aria-label="Retour aux assistants"
          onClick={() => (dirty ? setAsking('leave') : onClose())}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <div className="min-w-0 flex-1 max-split:contents">
          <h1
            ref={titleRef}
            tabIndex={-1}
            className="min-w-0 truncate text-xl leading-tight font-bold outline-none max-split:flex-1"
          >
            {title}
          </h1>
          <p
            role="status"
            className="text-sm leading-snug text-muted max-split:order-last max-split:basis-full split:line-clamp-2"
          >
            {status}
          </p>
        </div>
        {saved === null ? (
          <button type="button" aria-disabled={busy} onClick={onCreate} className={MAIN_BUTTON}>
            Créer
          </button>
        ) : (
          <div className="flex items-center gap-2 max-split:basis-full">
            {dirty || hasDraft ? (
              <>
                <button
                  type="button"
                  disabled={!dirty}
                  aria-disabled={busy}
                  onClick={() => saveThen(async () => 'Brouillon enregistré.')}
                  className={BUTTON}
                >
                  Enregistrer
                </button>
                <button type="button" aria-disabled={busy} onClick={onPublish} className={MAIN_BUTTON}>
                  Publier
                </button>
              </>
            ) : (
              // Nothing to save: what comes next is to use it.
              <button type="button" onClick={() => onChat(saved.id)} className={MAIN_BUTTON}>
                Discuter
              </button>
            )}
            {menu}
          </div>
        )}
      </PageHeader>
      <div
        className={`mr-(--source,0px) min-h-0 flex-1 overflow-y-auto ${coveredBy(previewOpen)}`}
      >
        <div className="mx-auto max-w-180 px-4 pt-3.5 pb-10 split:px-7">
          {asking === 'leave' && (
            <div className="mb-4">
              <UnsavedAgentBox onStay={() => setAsking(null)} onLeave={() => onClose()} />
            </div>
          )}
          {asking === 'discard' && saved !== null && (
            <div className="mb-4">
              <ConfirmBox
                title="Abandonner ce brouillon ?"
                confirmLabel="Abandonner"
                cancelLabel="Garder"
                onConfirm={() => {
                  setAsking(null)
                  void run(async () => {
                    await discardConfiguredAgentDraft(orgId, saved.id)
                    await readAgain(saved.id)
                    return 'Brouillon abandonné.'
                  })
                }}
                onCancel={() => setAsking(null)}
              >
                Vos modifications non publiées seront perdues.
              </ConfirmBox>
            </div>
          )}
          <p role="status" className="text-sm text-pretty wrap-anywhere text-muted">
            {notice}
          </p>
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
                onClick={() => {
                  setDeletions(0)
                  setStep(id)
                }}
                className={`${TOGGLE} max-split:text-[0.8125rem]`}
              >
                {saved === null ? `${i + 1}. ${STEP_LABELS[id]}` : STEP_LABELS[id]}
              </button>
            ))}
          </div>
          {failure !== null && failure.field === null && (
            <div className="mb-6 space-y-3">
              {error(null)}
              {failure.isStale && saved !== null && (
                <button
                  type="button"
                  onClick={() =>
                    void run(async () => {
                      await readAgain(saved.id)
                      return 'Brouillon rechargé.'
                    })
                  }
                  className={BUTTON}
                >
                  Recharger
                </button>
              )}
            </div>
          )}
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
                  nameError={error('name')}
                  questionsError={error('questions')}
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
              <AgentSharing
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
            <Deletion
              key={deletions}
              asked={deletions > 0}
              label="Supprimer l'assistant"
              name={saved.name}
              onDelete={async () => {
                await deleteConfiguredAgent(orgId, saved.id)
                onClose(`« ${saved.name} » est supprimé.`)
              }}
            >
              Plus personne ne pourra continuer ses conversations. C'est définitif.
            </Deletion>
          )}
        </div>
      </div>
      <AgentPreview
        name={title}
        description={draft.description.trim()}
        ownerName={ownerName}
        bases={draft.knowledgeBaseIds.length}
        questions={sentBy(draft).suggested_questions}
        modelName={nameOfModel(startModel)}
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
      />
    </div>
  )
}
