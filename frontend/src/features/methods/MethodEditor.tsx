import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import {
  type ExpectedItem,
  type MethodDetail,
  type MethodDraft,
  createMethod,
  getMethod,
  getMethodDraft,
  updateMethod,
} from '../../lib/api'
import { sharingLabel } from '../../lib/agents'
import { errorMessage, messageFor } from '../../lib/errors'
import { useLeaveGuard } from '../../lib/leaveGuard'
import { CAPABILITY_LABELS } from '../../lib/missions'
import { CALENDAR_PERIODS } from '../../lib/personalSources'
import { UnsavedAgentBox } from '../agents/UnsavedAgentBox'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'
import { codeOf } from '../agents/useConfiguredAgents'
import { KnowledgeBasePicker } from '../chat/KnowledgeBasePicker'
import { ToolName } from '../chat/ToolCalls'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { TextField } from '../workflows/TextField'
import { WorkflowFrame } from '../workflows/WorkflowFrame'
import { MethodSharing } from './MethodSharing'
import { MethodVariables } from './MethodVariables'
import {
  MAX,
  type MethodForm,
  type Mistake,
  type TaskForm,
  callKey,
  changeTexts,
  formOf,
  mistakeIn,
  textsIn,
  textsOf,
} from './methodForm'

/** A Mission that worked, or a method of mine. */
export type MethodSource = { missionId: string } | { methodId: string }

interface Props {
  orgId: string
  source: MethodSource
  canManageSpending: boolean
  onChanged: () => void
  onLaunch: (methodId: string) => void
  onClose: () => void
}

type Loaded =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; from: { missionId: string; draft: MethodDraft } | MethodDetail }

/** The form of a new method, from what its Mission gives, or of one of mine, once it is read. */
export function MethodEditor({ source, ...props }: Props) {
  const { orgId, onClose } = props
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' })
  const missionId = 'missionId' in source ? source.missionId : null
  const methodId = 'methodId' in source ? source.methodId : null

  useEffect(() => {
    let mounted = true
    const asked =
      missionId !== null
        ? getMethodDraft(orgId, missionId).then((draft) => ({ missionId, draft }))
        : getMethod(orgId, methodId ?? '')
    asked.then(
      (from) => mounted && setLoaded({ status: 'ready', from }),
      (error: unknown) => mounted && setLoaded({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, missionId, methodId])

  if (loaded.status === 'ready') {
    const { from } = loaded
    const isNew = 'draft' in from
    return (
      <Form
        {...props}
        method={isNew ? null : from}
        mission={isNew ? { id: from.missionId, draft: from.draft } : null}
      />
    )
  }
  return (
    <WorkflowFrame title="Méthode" takesFocus onBack={onClose}>
      {loaded.status === 'loading' ? (
        <p className="text-muted">Chargement de la méthode…</p>
      ) : (
        <p role="alert" className="text-danger">
          {messageFor(loaded.code, { purpose: 'method' })}
        </p>
      )}
    </WorkflowFrame>
  )
}

/**
 * The editor (FR-1 to FR-6): the questions, then every text, task by task. Nothing of the plan is
 * hidden, for the person is the one who sees what is private in it (FR-4); what cannot change (what
 * a task does, what it waits for) is shown as it is.
 */
function Form({
  orgId,
  method,
  mission,
  canManageSpending,
  onChanged,
  onLaunch,
  onClose,
}: Omit<Props, 'source'> & {
  method: MethodDetail | null
  mission: { id: string; draft: MethodDraft } | null
}) {
  const [saved, setSaved] = useState(method)
  const [form, setForm] = useState<MethodForm>(() =>
    formOf(method ?? (mission as { draft: MethodDraft }).draft),
  )
  const [reference, setReference] = useState(() => JSON.stringify(textsOf(form)))
  const [readAgain, setReadAgain] = useState(false)
  const [mistake, setMistake] = useState<Mistake | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const bases = useKnowledgeBases(orgId)
  const root = useRef<HTMLDivElement>(null)
  const confirmId = useId()
  // A new object for each failure: the same mistake twice takes the focus twice.
  useLayoutEffect(() => {
    if (mistake !== null) root.current?.querySelector<HTMLElement>('[data-failure]')?.focus()
  }, [mistake])

  const dirty = JSON.stringify(textsOf(form)) !== reference
  const unchanged = saved !== null && !dirty
  useLeaveGuard(dirty)

  const change = (next: MethodForm) => {
    setForm(next)
    setMistake(null)
    setNotice(null)
  }
  const edit = (patch: Partial<MethodForm>) => change({ ...form, ...patch })
  const editTask = (index: number, patch: Partial<TaskForm>) =>
    edit({ tasks: form.tasks.with(index, { ...form.tasks[index], ...patch }) })
  const errorAt = (at: string) => (mistake?.at === at ? mistake.message : null)

  const save = async () => {
    if (busy || unchanged) return
    const wrong =
      mistakeIn(form) ??
      (saved === null && !readAgain
        ? { at: 'confirmed', message: 'Relisez tous les textes, puis cochez cette case.' }
        : null)
    if (wrong !== null) {
      setMistake(wrong)
      setNotice(null)
      return
    }
    setBusy(true)
    setMistake(null)
    setNotice(null)
    try {
      const texts = textsOf(form)
      const kept =
        saved === null
          ? await createMethod(orgId, mission?.id ?? '', texts)
          : await updateMethod(orgId, saved.id, texts)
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
      setReference(JSON.stringify(texts))
      setNotice(
        saved === null
          ? 'Méthode créée. Vous seul pouvez la lancer.'
          : 'Enregistré. Valable au prochain lancement.',
      )
      onChanged()
    } catch (error) {
      setMistake({ at: 'whole', message: errorMessage(error, { purpose: 'method' }) })
    } finally {
      setBusy(false)
    }
  }

  const status = dirty
    ? saved === null
      ? 'Pas encore enregistrée'
      : 'Modifications non enregistrées'
    : (notice ?? (saved === null ? 'Pas encore enregistrée' : sharingLabel(saved)))
  const mine = bases.state.status === 'ready' ? bases.state.bases.map((base) => base.id) : null
  const removed = saved === null && mission !== null ? mission.draft.removed : 0

  return (
    <WorkflowFrame
      title={form.name.trim() || (saved === null ? 'Nouvelle méthode' : 'Méthode sans nom')}
      status={status}
      takesFocus
      onBack={() => (dirty ? setLeaving(true) : onClose())}
      action={
        // Never `disabled`: once everything is saved, it would lose the focus.
        <button
          type="button"
          aria-disabled={busy || unchanged}
          onClick={() => void save()}
          className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
        >
          {saved === null ? 'Créer' : 'Enregistrer'}
        </button>
      }
    >
      <div ref={root}>
        {leaving && (
          <div className="mb-6">
            <UnsavedAgentBox onStay={() => setLeaving(false)} onLeave={onClose} />
          </div>
        )}
        <FailureText message={errorAt('whole')} />
        {/* What is typed while saving would not be saved. */}
        <fieldset disabled={busy} className="min-w-0 space-y-9">
          <div className="space-y-6">
            <TextField
              label="Nom"
              value={form.name}
              max={MAX.name}
              error={errorAt('name')}
              onChange={(name) => edit({ name })}
            />
            <TextField
              label="Description"
              value={form.description}
              max={MAX.description}
              rows={2}
              optional
              onChange={(description) => edit({ description })}
            />
          </div>
          <MethodVariables
            orgId={orgId}
            form={form}
            mistake={mistake}
            source={
              saved === null && mission !== null
                ? { missionId: mission.id, help: mission.draft.help }
                : null
            }
            canManageSpending={canManageSpending}
            onChange={change}
          />
          <Part title="But">
            {removed > 0 && (
              <p className="rounded-lg bg-page px-4 py-3.5 text-pretty text-warn">
                {removed > 1
                  ? `${removed} détails privés sont remplacés par […] dans les textes.`
                  : 'Un détail privé est remplacé par […] dans les textes.'}
              </p>
            )}
            <TextField
              label="Objectif"
              value={form.goal}
              max={MAX.sentence}
              rows={2}
              error={errorAt('goal')}
              onChange={(goal) => edit({ goal })}
            />
            <TextField
              label="Résultat rendu"
              value={form.deliverable}
              max={MAX.sentence}
              rows={2}
              error={errorAt('deliverable')}
              onChange={(deliverable) => edit({ deliverable })}
            />
            <Sentences
              what="Contrainte"
              add="Ajouter une contrainte"
              texts={form.constraints}
              least={0}
              most={MAX.constraints}
              errorAt={(i) => errorAt(`constraint-${i}`)}
              onText={(i, text) => edit({ constraints: form.constraints.with(i, text) })}
              onAdd={() => edit({ constraints: [...form.constraints, ''] })}
              onRemove={(i) => edit({ constraints: form.constraints.toSpliced(i, 1) })}
            />
          </Part>
          <Part title="Tâches">
            {form.tasks.map((task, i) => (
              <TaskFields
                key={i}
                index={i}
                task={task}
                errorAt={(field) => errorAt(`task-${i}-${field}`)}
                onChange={(patch) => editTask(i, patch)}
              >
                {task.capability === 'search' && (
                  <div>
                    <FailureText message={errorAt(`task-${i}-bases`)} />
                    <KnowledgeBasePicker
                      purpose="method"
                      state={bases.state}
                      selected={task.baseIds}
                      unreadable={
                        mine === null ? [] : task.baseIds.filter((base) => !mine.includes(base))
                      }
                      onChange={(baseIds) => editTask(i, { baseIds })}
                    />
                  </div>
                )}
              </TaskFields>
            ))}
          </Part>
          <Part title="Attendu dans le résultat">
            <Sentences
              what="Attendu"
              add="Ajouter un attendu"
              texts={form.items.map((item) => item.text)}
              forms={form.items.map((item) => item.form)}
              least={1}
              most={MAX.items}
              errorAt={(i) => errorAt(`item-${i}`)}
              onText={(i, text) => edit({ items: form.items.with(i, { ...form.items[i], text }) })}
              onAdd={() => edit({ items: [...form.items, { text: '', form: 'text' }] })}
              onRemove={(i) => edit({ items: form.items.toSpliced(i, 1) })}
            />
          </Part>
          {saved === null && (
            <div className="border-t border-line pt-6">
              <label className="flex cursor-pointer items-center gap-3 font-semibold">
                <input
                  type="checkbox"
                  checked={readAgain}
                  aria-invalid={errorAt('confirmed') !== null}
                  aria-describedby={errorAt('confirmed') === null ? undefined : confirmId}
                  data-failure={errorAt('confirmed') === null ? undefined : ''}
                  onChange={(e) => {
                    setReadAgain(e.target.checked)
                    setMistake(null)
                  }}
                  className="size-5 shrink-0 accent-brand"
                />
                J'ai relu tous les textes : rien n'y est privé.
              </label>
              {errorAt('confirmed') !== null && (
                <p id={confirmId} role="alert" className="mt-1.5 text-sm text-danger">
                  {errorAt('confirmed')}
                </p>
              )}
            </div>
          )}
        </fieldset>
        {saved !== null && (
          <>
            <div className="mt-10 border-t border-line pt-6">
              <button
                type="button"
                aria-disabled={busy || dirty}
                onClick={() => !busy && !dirty && onLaunch(saved.id)}
                className={`${BUTTON} aria-disabled:text-muted`}
              >
                Lancer
              </button>
            </div>
            <MethodSharing
              orgId={orgId}
              method={saved}
              onChange={(shared) => {
                setSaved((current) => (current === null ? null : { ...current, ...shared }))
                setNotice(null)
                onChanged()
              }}
            />
          </>
        )}
      </div>
    </WorkflowFrame>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="space-y-5">
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        {title}
      </h2>
      {children}
    </section>
  )
}

/** What a task does is told, never changed (FR-6). */
function TaskFields({ index, task, errorAt, onChange, children }: {
  index: number
  task: TaskForm
  errorAt: (field: string) => string | null
  onChange: (patch: Partial<TaskForm>) => void
  children: ReactNode
}) {
  const { capability } = task
  const looksForWords = capability === 'search' || capability === 'web_search'
  return (
    <fieldset className="min-w-0 space-y-4 rounded-lg border border-line p-4 split:p-5">
      <legend className="px-1.5 font-semibold">
        {index + 1}. {CAPABILITY_LABELS[capability]}
      </legend>
      <TextField
        label="Nom de la tâche"
        value={task.name}
        max={MAX.taskName}
        error={errorAt('name')}
        onChange={(name) => onChange({ name })}
      />
      <TextField
        label={looksForWords ? 'Mots à chercher' : 'Consigne'}
        value={task.instructions}
        max={MAX.instructions}
        rows={looksForWords ? 2 : 4}
        error={errorAt('instructions')}
        onChange={(instructions) => onChange({ instructions })}
      />
      <TextField
        label="Ce qu'elle rend"
        value={task.expected}
        max={MAX.sentence}
        rows={2}
        error={errorAt('expected')}
        onChange={(expected) => onChange({ expected })}
      />
      <ServiceFields index={index} task={task} errorAt={errorAt} onChange={onChange} />
      {children}
    </fieldset>
  )
}

/** Of the mail, the calendar and an external tool (spec 044, FR-15): what is told, then the texts. */
function ServiceFields({ index, task, errorAt, onChange }: {
  index: number
  task: TaskForm
  errorAt: (field: string) => string | null
  onChange: (patch: Partial<TaskForm>) => void
}) {
  const { words, period, recentDays, tool, calls } = task
  if (words !== null) {
    return (
      <>
        {period !== null && <p>{CALENDAR_PERIODS[period]}</p>}
        {recentDays !== null && <p>{recentDays} derniers jours</p>}
        <TextField
          label="Mots à chercher"
          value={words}
          max={MAX.sentence}
          optional
          error={errorAt('words')}
          onChange={(changed) => onChange({ words: changed })}
        />
      </>
    )
  }
  if (tool === null) return null
  return (
    <>
      <ToolName tool={tool} />
      {calls.flatMap((call, j) =>
        textsIn(call).map(({ path, text }) => {
          const key = callKey(index, j, path)
          const name = path.join(' › ')
          return (
            <TextField
              key={key}
              label={calls.length > 1 ? `Appel ${j + 1} : ${name}` : name}
              value={text}
              max={MAX.callText}
              rows={2}
              optional
              error={errorAt(key.slice(`task-${index}-`.length))}
              onChange={(changed) =>
                onChange({
                  calls: calls.with(
                    j,
                    changeTexts(call, (one, at) =>
                      callKey(index, j, at) === key ? changed : one,
                    ),
                  ),
                })
              }
            />
          )
        }),
      )}
    </>
  )
}

const FORM_WORDS: Readonly<Record<ExpectedItem['form'], string>> = {
  text: '',
  table: ' (tableau)',
  list: ' (liste)',
}

/** A few sentences, one to a field: they are changed, added and removed. */
function Sentences({ what, add, texts, forms, least, most, errorAt, onText, onAdd, onRemove }: {
  /** « Contrainte 2 » */
  what: string
  add: string
  texts: readonly string[]
  forms?: readonly ExpectedItem['form'][]
  least: number
  most: number
  errorAt: (index: number) => string | null
  onText: (index: number, text: string) => void
  onAdd: () => void
  onRemove: (index: number) => void
}) {
  const addButton = useRef<HTMLButtonElement>(null)
  const [added, setAdded] = useState(false)
  return (
    <div className="space-y-4">
      {texts.map((text, i) => {
        const label = `${what} ${i + 1}`
        return (
          <div key={i} className="flex items-end gap-2">
            <div className="min-w-0 flex-1">
              <TextField
                label={label + (forms === undefined ? '' : FORM_WORDS[forms[i]])}
                value={text}
                max={MAX.sentence}
                autoFocus={added && i === texts.length - 1}
                error={errorAt(i)}
                onChange={(changed) => onText(i, changed)}
              />
            </div>
            {texts.length > least && (
              <button
                type="button"
                aria-label={`Retirer : ${label}`}
                onClick={() => {
                  setAdded(false)
                  onRemove(i)
                  addButton.current?.focus()
                }}
                className={BUTTON}
              >
                Retirer
              </button>
            )}
          </div>
        )
      })}
      <button
        ref={addButton}
        type="button"
        aria-disabled={texts.length >= most}
        onClick={() => {
          if (texts.length >= most) return
          setAdded(true)
          onAdd()
        }}
        className={`${BUTTON} aria-disabled:text-muted`}
      >
        {add}
      </button>
    </div>
  )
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
