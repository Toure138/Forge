import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  ApiError,
  type MailAccessMode,
  type PersonalSource,
  WORKFLOW_AGENT,
  type WorkflowBlock,
  type WorkflowDetail,
  type WorkflowProposal,
  createWorkflow,
  getWorkflow,
  updateWorkflow,
} from '../../lib/api'
import { sharingLabel } from '../../lib/agents'
import { WORKFLOW_RULE_MESSAGES, errorMessage, messageFor } from '../../lib/errors'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { PERSONAL_SOURCES } from '../../lib/personalSources'
import { BLOCK_LABELS } from '../../lib/workflows'
import { DefaultModelField } from '../agents/DefaultModelField'
import { UnsavedAgentBox } from '../agents/UnsavedAgentBox'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'
import { codeOf } from '../agents/useConfiguredAgents'
import { KnowledgeBasePicker } from '../chat/KnowledgeBasePicker'
import { useUsableModels } from '../chat/useUsableModels'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { MoreAbout } from '../layout/MoreAbout'
import { type CardFocus, StepCard } from './StepCard'
import { TextField } from './TextField'
import { WRITTEN_BY_A_MODEL } from './WorkflowDescribe'
import { WorkflowFrame } from './WorkflowFrame'
import { WorkflowSharing } from './WorkflowSharing'
import type { WorkflowExample } from './examples'
import {
  DESCRIPTION_MAX,
  MAX_STEPS,
  NAME_MAX,
  type StepDraft,
  type StepFailure,
  type WorkflowDraft,
  brokenRule,
  canAdd,
  draftFrom,
  draftOf,
  emptyDraft,
  inputOf,
  missingIn,
  newStep,
  placeOf,
  personalSource,
} from './workflowDraft'

interface Props {
  orgId: string
  /** What the organization allows of each source of mine; nothing by default. */
  access?: Readonly<Record<PersonalSource, MailAccessMode>>
  /** Null: a new workflow. */
  workflowId: string | null
  /** What a new workflow is a copy of (spec 019); none: it starts from scratch. */
  example?: WorkflowExample
  /** Or what a model proposed (spec 021): untrusted texts, with explanations that are never sent. */
  proposal?: WorkflowProposal
  /**
   * Back to the examples, or to the need, as long as a new workflow is not saved; then, and without
   * it, `onClose`.
   */
  onStart?: () => void
  onChanged: () => void
  /** « Essayer »: the launch of the workflow, once saved. */
  onLaunch: (workflowId: string) => void
  onClose: () => void
}

const NO_ACCESS = { mail: 'off', calendar: 'off' } as const

type Loaded =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; workflow: WorkflowDetail | null }

/** The form of a new workflow, or of one of mine once it is read. */
export function WorkflowEditor({ workflowId, ...props }: Props) {
  const { orgId, onClose } = props
  const [loaded, setLoaded] = useState<Loaded>(
    workflowId === null ? { status: 'ready', workflow: null } : { status: 'loading' },
  )

  useEffect(() => {
    if (workflowId === null) return
    let mounted = true
    getWorkflow(orgId, workflowId).then(
      (workflow) => mounted && setLoaded({ status: 'ready', workflow }),
      (error: unknown) => mounted && setLoaded({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, workflowId])

  if (loaded.status === 'ready') return <WorkflowForm workflow={loaded.workflow} {...props} />
  return (
    <WorkflowFrame title="Workflow" takesFocus onBack={onClose}>
      {loaded.status === 'loading' ? (
        <p className="text-muted">Chargement du workflow…</p>
      ) : (
        <p role="alert" className="text-danger">
          {messageFor(loaded.code)}
        </p>
      )}
    </WorkflowFrame>
  )
}

/** Why nothing was saved, and where: a field, one of the steps, their number, or the whole. */
type Failure =
  | { at: 'whole' | 'name' | 'bases' | 'model' | 'steps'; message: string }
  | ({ at: 'step' } & StepFailure)

/** What a refusal of the server is about; the others are about the whole workflow. */
const FIELD_OF_CODE: Readonly<Record<string, 'bases' | 'model'>> = {
  knowledge_base_not_found: 'bases',
  not_a_knowledge_base_member: 'bases',
  model_not_allowed: 'model',
  model_not_available: 'model',
}

const WORKFLOW_MODELS = { kind: 'builtin', name: WORKFLOW_AGENT } as const
const BLOCKS: readonly { block: WorkflowBlock; note: string }[] = [
  { block: 'ask', note: 'Vous pose des questions avant le lancement. Gratuit.' },
  { block: 'search', note: 'Trouve des documents dans vos bases. Gratuit.' },
  { block: 'read', note: 'Lit chaque document trouvé et prend des notes. Payant.' },
  { block: 'write', note: 'Écrit un texte avec ses sources. Payant.' },
  { block: 'approve', note: 'Attend votre accord avant de continuer. Gratuit.' },
]

/**
 * The editor (FR-2 to FR-7): one column, a card per step, ordinary buttons. The rules of the server
 * are checked before anything is sent; a refusal, from here or from it, shows its place, takes the
 * focus there, and leaves everything that was typed.
 */
function WorkflowForm({
  orgId,
  access = NO_ACCESS,
  workflow,
  example,
  proposal,
  onStart,
  onChanged,
  onLaunch,
  onClose,
}: Omit<Props, 'workflowId'> & { workflow: WorkflowDetail | null }) {
  const [saved, setSaved] = useState(workflow)
  const start = proposal ?? example
  const [draft, setDraft] = useState<WorkflowDraft>(() =>
    workflow !== null
      ? draftOf(workflow)
      : start !== undefined
        ? draftFrom(start)
        : emptyDraft(),
  )
  /** By step: each reason follows its own, and goes away with it. */
  const [reasons] = useState(
    () => new Map(proposal?.why.map((why, i) => [draft.steps[i].key, why])),
  )
  /** What the server holds, to tell a change; the form as it opened for a new workflow. */
  const [reference, setReference] = useState(() => JSON.stringify(inputOf(draft)))
  const [failure, setFailure] = useState<Failure | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const bases = useKnowledgeBases(orgId)
  const root = useRef<HTMLDivElement>(null)

  const { steps } = draft
  const source = personalSource(steps)
  const { mail: mailAccess, calendar: calendarAccess } = access
  const [personal, setPersonal] = useState<readonly PersonalSource[]>([])
  useEffect(() => {
    let mounted = true
    const allowed: PersonalSource[] = []
    if (mailAccess !== 'off') allowed.push('mail')
    if (calendarAccess !== 'off') allowed.push('calendar')
    void Promise.all(
      allowed.map((one) =>
        PERSONAL_SOURCES[one].read().then(
          (mine) => (mine.available && mine.can_connect ? [one] : []),
          () => [],
        ),
      ),
    ).then((found) => { if (mounted) setPersonal(found.flat()) })
    return () => { mounted = false }
  }, [mailAccess, calendarAccess, orgId])
  const dirty = JSON.stringify(inputOf(draft)) !== reference
  const unchanged = saved !== null && !dirty
  /** Until it is saved, a proposal was paid for: leaving loses it, even unchanged (FR-9). */
  const explained = saved === null ? proposal : undefined
  const toLose = dirty || explained !== undefined
  useLeaveGuard(toLose)

  // The bases plugged that are not in my list: I can read them no longer (FR-27).
  const mine = bases.state.status === 'ready' ? bases.state.bases.map((b) => b.id) : null
  const plugged = saved?.knowledge_bases.map((b) => b.id) ?? []
  const unreadable =
    mine === null
      ? []
      : [...new Set([...plugged, ...draft.knowledgeBaseIds])].filter((id) => !mine.includes(id))
  // The server refuses the whole question for one base I cannot read: never sent to it.
  const usable = useUsableModels(
    orgId,
    WORKFLOW_MODELS,
    source !== null ? [] : draft.knowledgeBaseIds.filter((id) => mine?.includes(id)),
  ).state

  /** What to focus once it is shown: what is wrong, or a part of the card of a step. */
  const [focusOn, setFocusOn] = useState<
    { target: 'failure' } | { target: 'add' } | { target: CardFocus; key: number } | null
  >(null)
  useLayoutEffect(() => {
    if (focusOn === null) return
    const find = (selector: string) => root.current?.querySelector<HTMLElement>(selector)
    if (focusOn.target === 'failure') return find('[data-failure]')?.focus()
    if (focusOn.target === 'add') return find('[data-focus="add"]')?.focus()
    const card = `[data-step="${focusOn.key}"]`
    // At the end of its way, a button can no longer be used: the other one takes its place.
    const usual = find(`${card} [data-focus="${focusOn.target}"]:not(:disabled)`)
    ;(usual ?? find(`${card} [data-focus]:not(h3):not(:disabled)`))?.focus()
  }, [focusOn])

  const edit = (patch: Partial<WorkflowDraft>) => {
    setDraft((current) => ({ ...current, ...patch }))
    setFailure(null)
    setNotice(null)
  }
  const fail = (next: Failure) => {
    setFailure(next)
    setNotice(null)
    setFocusOn({ target: 'failure' })
  }

  const add = (block: WorkflowBlock, place = placeOf(block, steps)) => {
    const step = newStep(block)
    edit({ steps: steps.toSpliced(place, 0, step) })
    setAnnouncement(`${BLOCK_LABELS[block]} est ajouté à l'étape ${place + 1}.`)
    setFocusOn({ target: 'title', key: step.key })
  }
  const move = (index: number, by: -1 | 1) => {
    const step = steps[index]
    const place = index + by
    edit({ steps: steps.toSpliced(index, 1).toSpliced(place, 0, step) })
    setAnnouncement(
      `${BLOCK_LABELS[step.block]} est maintenant l'étape ${place + 1} sur ${steps.length}.`,
    )
    setFocusOn({ target: by === -1 ? 'up' : 'down', key: step.key })
  }
  const remove = (index: number) => {
    const left = steps.toSpliced(index, 1)
    edit({ steps: left })
    setAnnouncement(`${BLOCK_LABELS[steps[index].block]}, étape ${index + 1}, est supprimé.`)
    const next = left.at(index) ?? left.at(-1)
    setFocusOn(next === undefined ? { target: 'add' } : { target: 'title', key: next.key })
  }

  /** The first thing that the server would refuse. */
  const check = (): Failure | null => {
    if (draft.name.trim() === '') return { at: 'name', message: 'Donnez un nom à ce workflow.' }
    if (source === null && draft.knowledgeBaseIds.length === 0) {
      return { at: 'bases', message: 'Choisissez au moins une base.' }
    }
    const broken = brokenRule(steps.map((step) => step.block), source, inputOf(draft).knowledge_base_ids)
    if (broken !== null) {
      return misplaced(steps, broken.step_index, WORKFLOW_RULE_MESSAGES[broken.rule])
    }
    const missing = missingIn(steps)
    return missing === null ? null : { at: 'step', ...missing }
  }

  /** The workflow as the server keeps it, or null: nothing was saved, and the screen says why. */
  const save = async (): Promise<WorkflowDetail | null> => {
    const wrong = check()
    if (wrong !== null) {
      fail(wrong)
      return null
    }
    if (unchanged) return saved
    setBusy(true)
    setFailure(null)
    setNotice(null)
    try {
      const input = inputOf(draft)
      const kept =
        saved === null
          ? await createWorkflow(orgId, input)
          : await updateWorkflow(orgId, saved.id, input)
      // The sharing acts apart: this answer may be older than a change made meanwhile.
      setSaved((current) =>
        current === null
          ? kept
          : {
              ...kept,
              shared_with_organization: current.shared_with_organization,
              shares: current.shares,
            },
      )
      setReference(JSON.stringify(input))
      setNotice(
        saved === null
          ? 'Workflow créé. Vous seul pouvez le lancer.'
          : 'Enregistré. Valable au prochain lancement.',
      )
      onChanged()
      return kept
    } catch (error) {
      const refused = error instanceof ApiError ? error.workflow : null
      const message = errorMessage(error)
      const field = FIELD_OF_CODE[codeOf(error)]
      if (refused !== null) fail(misplaced(steps, refused.step_index, message))
      else fail({ at: field ?? 'whole', message })
      if (field === 'bases') void bases.reload()
      return null
    } finally {
      setBusy(false)
    }
  }

  const onSave = () => {
    if (!busy && !unchanged) void save()
  }
  const onTry = async () => {
    if (busy) return
    const kept = await save()
    if (kept !== null) onLaunch(kept.id)
  }

  const messageAt = (at: Failure['at']) => (failure?.at === at ? failure.message : null)
  const copying = saved === null && start !== undefined
  const status =
    dirty || copying
      ? saved === null
        ? 'Pas encore enregistré'
        : 'Modifications non enregistrées'
      : (notice ?? (saved === null ? 'Privé' : sharingLabel(saved)))
  const toStart = saved === null ? onStart : undefined
  const leave = toStart ?? onClose

  return (
    <WorkflowFrame
      title={draft.name.trim() || (saved === null ? 'Nouveau workflow' : 'Workflow sans nom')}
      status={status}
      takesFocus
      onBack={() => (toLose ? setLeaving(true) : leave())}
      backLabel={toStart && (proposal ? 'Retour à votre besoin' : 'Retour aux exemples')}
      action={
        <div className="flex gap-2">
          {/* Never `disabled`: once everything is saved, it would lose the focus. */}
          <button
            type="button"
            aria-disabled={busy || unchanged}
            onClick={onSave}
            className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
          >
            {saved === null ? 'Créer' : 'Enregistrer'}
          </button>
          {saved !== null && unchanged && !busy && (
            <button type="button" onClick={() => onLaunch(saved.id)} className={MAIN_BUTTON}>
              Lancer
            </button>
          )}
        </div>
      }
    >
      <div ref={root}>
        {copying && (
          <p className="mb-6 text-pretty">
            Choisissez vos bases, puis adaptez les étapes si vous le souhaitez.
          </p>
        )}
        {leaving && (
          <div className="mb-6">
            <UnsavedAgentBox onStay={() => setLeaving(false)} onLeave={leave}>
              {explained &&
                'Cette proposition et vos modifications seront perdues. Votre besoin reste écrit.'}
            </UnsavedAgentBox>
          </div>
        )}
        {explained && <Explanations proposal={explained} />}
        <FailureText message={messageAt('whole')} />
        {/* What is typed while saving would not be saved. */}
        <fieldset disabled={busy} className="min-w-0 space-y-8">
          <div className="space-y-6">
            <TextField
              label="Nom"
              value={draft.name}
              max={NAME_MAX}
              hint="Exemple : Comparer des contrats"
              error={messageAt('name')}
              onChange={(name) => edit({ name })}
            />
            <TextField
              label="Description"
              value={draft.description}
              max={DESCRIPTION_MAX}
              rows={2}
              optional
              onChange={(description) => edit({ description })}
            />
          </div>
          {source === null && <div>
            <FailureText message={messageAt('bases')} />
            <KnowledgeBasePicker
              purpose="workflow"
              state={bases.state}
              selected={draft.knowledgeBaseIds}
              unreadable={unreadable}
              onChange={(knowledgeBaseIds) => edit({ knowledgeBaseIds })}
            />
          </div>}
          <div>
            <FailureText message={messageAt('model')} />
            <DefaultModelField
              purpose="workflow"
              state={usable}
              value={draft.defaultModelId}
              onChange={(defaultModelId) => edit({ defaultModelId })}
            />
          </div>
          <div>
            <h2 className="text-xl leading-snug font-bold">Étapes</h2>
            <p className="mt-1 text-pretty text-muted">
              De 2 à 6 étapes. N'écrivez rien de secret ici.
            </p>
            <FailureText message={messageAt('steps')} />
            <p role="status" className="mt-2 text-sm text-muted">
              {announcement}
            </p>
            <div className="mt-3 space-y-4">
              {steps.map((step, i) => (
                <StepCard
                  key={step.key}
                  steps={steps}
                  index={i}
                  failure={failure?.at === 'step' && failure.key === step.key ? failure : null}
                  onChange={(next) => edit({ steps: steps.with(i, next) })}
                  onMove={(by) => move(i, by)}
                  onDelete={() => remove(i)}
                  onAddApproval={() => add('approve', i)}
                  personal={personal}
                  why={explained && reasons.get(step.key)}
                />
              ))}
            </div>
            <AddStep steps={steps} onAdd={(block) => add(block)} />
          </div>
        </fieldset>
        <div className="mt-10 border-t border-line pt-6">
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => void onTry()}
            className={BUTTON}
          >
            Essayer
          </button>
          <MoreAbout about="l'essai">
            <p>
              Essayer enregistre le workflow, puis prépare un vrai lancement : son coût maximal
              s'affiche d'abord, et rien ne démarre sans votre accord.
            </p>
          </MoreAbout>
        </div>
        {saved !== null && (
          <WorkflowSharing
            orgId={orgId}
            workflow={saved}
            onChange={(shared) => {
              setSaved((current) => (current === null ? null : { ...current, ...shared }))
              setNotice(null)
              onChanged()
            }}
          />
        )}
      </div>
    </WorkflowFrame>
  )
}

/** What the model says of its proposal (spec 021, FR-6), until it is saved: plain text. */
function Explanations({ proposal }: { proposal: WorkflowProposal }) {
  const { not_done: notDone, to_check: toCheck, suited_base: suitedBase } = proposal
  return (
    <section
      aria-labelledby="proposal-explanations"
      className="mb-8 space-y-4 rounded-lg border border-line p-4 split:p-5"
    >
      <div>
        <h2 id="proposal-explanations" className="text-lg leading-snug font-bold">
          À propos de cette proposition
        </h2>
        <p className="mt-1 text-sm text-muted">{WRITTEN_BY_A_MODEL}</p>
      </div>
      <Sentences title="Ce que ce workflow ne fera pas" sentences={notDone} />
      <Sentences title="À vérifier" sentences={toCheck} />
      <p className="text-pretty wrap-anywhere">
        <span className="font-semibold">Base qui convient :</span> {suitedBase}
      </p>
    </section>
  )
}

function Sentences({ title, sentences }: { title: string; sentences: readonly string[] }) {
  if (sentences.length === 0) return null
  return (
    <div>
      <p className="font-semibold">{title}</p>
      <ul aria-label={title} className="mt-1 list-disc space-y-1 pl-5">
        {sentences.map((sentence, i) => (
          <li key={i} className="text-pretty wrap-anywhere">
            {sentence}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** A rule of FR-5 broken: at its step, or at their number (`index` null). */
function misplaced(steps: readonly StepDraft[], index: number | null, message: string): Failure {
  const step = index === null ? undefined : steps.at(index)
  return step === undefined
    ? { at: 'steps', message }
    : { at: 'step', key: step.key, field: 'place', message }
}

/** An error that belongs to no single field: it takes the focus itself. */
function FailureText({ message }: { message: string | null }) {
  if (message === null) return null
  return (
    <p role="alert" tabIndex={-1} data-failure="" className="mb-3 text-danger outline-none">
      {message}
    </p>
  )
}

function AddStep({
  steps,
  onAdd,
}: {
  steps: readonly StepDraft[]
  onAdd: (block: WorkflowBlock) => void
}) {
  const [open, setOpen] = useState(false)
  if (steps.length >= MAX_STEPS) {
    return (
      <p className="mt-5 text-sm text-muted">
        Vous avez atteint {MAX_STEPS} étapes, le maximum.
      </p>
    )
  }
  return (
    <div className="mt-5">
      <button
        type="button"
        data-focus="add"
        aria-expanded={open}
        onClick={() => setOpen((shown) => !shown)}
        className={BUTTON}
      >
        Ajouter une étape
      </button>
      {open && (
        <ul aria-label="Étapes à ajouter" className="mt-3 border-t border-line">
          {BLOCKS.map(({ block, note }) => {
            const possible = canAdd(block, steps)
            return (
              <li key={block} className="border-b border-line">
                <button
                  type="button"
                  disabled={!possible}
                  onClick={() => {
                    setOpen(false)
                    onAdd(block)
                  }}
                  className="block w-full cursor-pointer px-3 py-3 text-left hover:bg-control disabled:cursor-default disabled:text-muted disabled:hover:bg-transparent"
                >
                  <span className="block font-semibold">{BLOCK_LABELS[block]}</span>{' '}
                  <span className="block text-sm text-pretty text-muted">
                    {possible ? note : 'Déjà dans ce workflow : une seule fois suffit.'}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
