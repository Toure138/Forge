import { type ReactNode, useId, useState } from 'react'
import type { CalendarPeriod, PersonalSource } from '../../lib/api'
import { CALENDAR_PERIODS, PERSONAL_SOURCES } from '../../lib/personalSources'
import { BLOCK_LABELS } from '../../lib/workflows'
import { BUTTON, FIELD, FIELD_HINT } from '../agents/styles'
import { TextField } from './TextField'
import {
  type AskDraft,
  INSTRUCTIONS_MAX,
  MAX_DOCUMENTS,
  MAX_QUESTIONS,
  MAX_STEPS,
  MESSAGE_MAX,
  NAME_MAX,
  QUESTION_MAX,
  type QuestionDraft,
  SEARCH_TEXT_MAX,
  type SearchDraft,
  type StepDraft,
  type StepFailure,
  flowOf,
  newQuestion,
  questionsOf,
  readsUnchecked,
} from './workflowDraft'

/** What the editor may give the focus to in a card (`data-focus`). */
export type CardFocus = 'title' | 'up' | 'down'

interface Props {
  steps: readonly StepDraft[]
  index: number
  /** Why this step stopped the saving. */
  failure: StepFailure | null
  onChange: (step: StepDraft) => void
  onMove: (by: -1 | 1) => void
  onDelete: () => void
  /** FR-10: adds « Faire valider » before this step. */
  onAddApproval: () => void
  /**
   * Why a step of a proposal is there (spec 021): written by a model, plain text. Null: Forge added
   * the step. None: nothing to say.
   */
  /** The sources of mine that I may choose (specs 023 and 029). */
  personal?: readonly PersonalSource[]
  why?: string | null
}

const NAME_EXAMPLES: Readonly<Record<StepDraft['block'], string>> = {
  ask: 'Exemple : Que voulez-vous comparer ?',
  search: 'Exemple : Trouver les contrats',
  read: 'Exemple : Lire chaque contrat',
  write: 'Exemple : Tableau des différences',
  approve: 'Exemple : Vérifier la liste',
}

const CARD_BUTTON =
  'min-h-11 cursor-pointer rounded-full px-3 text-sm font-medium hover:bg-control disabled:cursor-default disabled:text-muted disabled:hover:bg-transparent'

/**
 * One step of a workflow (FR-3, FR-4): its place, its settings, and what it receives and gives.
 * An error on its place is read with its title; one on a setting, with its field.
 */
export function StepCard(props: Props) {
  const { steps, index, failure, onChange, onMove, onDelete, onAddApproval, personal, why } = props
  const id = useId()
  const step = steps[index]
  const flow = flowOf(steps, index)
  const misplaced = failure?.field === 'place'
  const number = index + 1

  return (
    <section
      aria-labelledby={`${id}-title`}
      data-step={step.key}
      className={`rounded-lg border p-4 split:p-5 ${misplaced ? 'border-danger' : 'border-edge'}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h3
          id={`${id}-title`}
          tabIndex={-1}
          data-focus="title"
          data-failure={misplaced ? '' : undefined}
          aria-describedby={misplaced ? `${id}-error` : undefined}
          className="text-lg leading-snug font-bold outline-none"
        >
          Étape {number} : {BLOCK_LABELS[step.block]}
        </h3>
        <div className="-mx-3 flex flex-wrap">
          <button
            type="button"
            aria-label={`Monter l'étape ${number}`}
            data-focus="up"
            disabled={index === 0}
            onClick={() => onMove(-1)}
            className={CARD_BUTTON}
          >
            Monter
          </button>
          <button
            type="button"
            aria-label={`Descendre l'étape ${number}`}
            data-focus="down"
            disabled={index === steps.length - 1}
            onClick={() => onMove(1)}
            className={CARD_BUTTON}
          >
            Descendre
          </button>
          <button
            type="button"
            aria-label={`Supprimer l'étape ${number}`}
            onClick={onDelete}
            className={`${CARD_BUTTON} text-warn`}
          >
            Supprimer
          </button>
        </div>
      </div>
      {misplaced && (
        <p id={`${id}-error`} role="alert" className="mt-2 text-pretty text-danger">
          {failure.message}
        </p>
      )}
      <p className="mt-2 text-[0.9375rem] text-pretty text-muted">
        <span className="font-semibold">Reçoit :</span> {flow.receives}.{' '}
        <span className="font-semibold">Rend :</span> {flow.gives}.
      </p>
      {why !== undefined && (
        <p className="mt-2 text-[0.9375rem] text-pretty wrap-anywhere">
          <span className="font-semibold">
            {why === null ? 'Ajoutée par Forge :' : "Pourquoi, selon le modèle d'IA :"}
          </span>{' '}
          {why ?? 'vous vérifiez la liste des documents avant de payer leur lecture.'}
        </p>
      )}
      <div className="mt-5 space-y-5">
        <TextField
          label="Nom de l'étape"
          value={step.name}
          max={NAME_MAX}
          hint={NAME_EXAMPLES[step.block]}
          error={failure?.field === 'name' ? failure.message : null}
          onChange={(name) => onChange({ ...step, name })}
        />
        <Settings step={step} steps={steps} failure={failure} onChange={onChange} personal={personal} />
      </div>
      {readsUnchecked(steps, index) && (
        <div className="mt-5 space-y-3 rounded-lg border border-line px-4 py-3.5 text-[0.9375rem]">
          <p className="text-pretty">
            Les documents trouvés seront lus sans vous montrer leur liste. Pour la vérifier avant de
            payer leur lecture, ajoutez une validation juste avant cette étape.
          </p>
          {steps.length < MAX_STEPS && (
            <button type="button" onClick={onAddApproval} className={BUTTON}>
              Ajouter Faire valider
            </button>
          )}
        </div>
      )}
    </section>
  )
}

interface SettingsProps<T extends StepDraft> {
  personal?: readonly PersonalSource[]
  step: T
  steps: readonly StepDraft[]
  failure: StepFailure | null
  onChange: (step: StepDraft) => void
}

function Settings({ step, failure, ...props }: SettingsProps<StepDraft>) {
  const instructions = failure?.field === 'instructions' ? failure.message : null
  switch (step.block) {
    case 'ask':
      return <AskSettings step={step} failure={failure} {...props} />
    case 'search':
      return <SearchSettings step={step} failure={failure} {...props} />
    case 'read':
      return (
        <TextField
          label="Ce qu'il faut relever"
          value={step.instructions}
          max={INSTRUCTIONS_MAX}
          rows={4}
          hint="Exemple : le préavis, les pénalités et la durée de chaque contrat."
          error={instructions}
          onChange={(text) => props.onChange({ ...step, instructions: text })}
        />
      )
    case 'write':
      return (
        <TextField
          label="Consigne"
          value={step.instructions}
          max={INSTRUCTIONS_MAX}
          rows={4}
          hint="Exemple : un tableau, une ligne par contrat, une colonne par point à comparer."
          error={instructions}
          onChange={(text) => props.onChange({ ...step, instructions: text })}
        />
      )
    case 'approve':
      return (
        <TextField
          label="Message à relire au moment de valider"
          value={step.message}
          max={MESSAGE_MAX}
          rows={2}
          optional
          hint="Exemple : Retirez les contrats qui ne sont plus en cours."
          onChange={(message) => props.onChange({ ...step, message })}
        />
      )
  }
}

const CHECK = 'flex min-h-11 cursor-pointer items-center gap-3 has-disabled:cursor-default'
const BOX = 'size-5 shrink-0 accent-brand'

function AskSettings({ step, failure, onChange }: SettingsProps<AskDraft>) {
  const { questions } = step
  /** The question just added takes the focus. */
  const [added, setAdded] = useState<number | null>(null)
  const field = failure?.field
  const wrong = typeof field === 'object' ? field.question : null
  const change = (key: number, patch: Partial<QuestionDraft>) =>
    onChange({ ...step, questions: questions.map((q) => (q.key === key ? { ...q, ...patch } : q)) })

  return (
    <div className="space-y-6">
      {questions.map((question, i) => (
        <div key={question.key} role="group" aria-label={`Question ${i + 1}`} className="space-y-3">
          <TextField
            label={`Question ${i + 1}`}
            value={question.text}
            max={QUESTION_MAX}
            autoFocus={question.key === added}
            hint={i === 0 ? 'Exemple : Quel type de contrat voulez-vous comparer ?' : undefined}
            error={wrong === question.key ? (failure?.message ?? null) : null}
            onChange={(text) => change(question.key, { text })}
          />
          <div className="flex flex-wrap items-end gap-x-5 gap-y-1">
            <Select
              label="Réponse"
              value={question.kind}
              onChange={(kind) => change(question.key, { kind: kind === 'long' ? 'long' : 'short' })}
              options={[
                ['short', 'Courte, quelques mots'],
                ['long', 'Longue, un texte à coller'],
              ]}
            />
            <label className={CHECK}>
              <input
                type="checkbox"
                checked={question.required}
                onChange={(e) => change(question.key, { required: e.target.checked })}
                className={BOX}
              />
              Obligatoire
            </label>
            {questions.length > 1 && (
              <button
                type="button"
                aria-label={`Supprimer la question ${i + 1}`}
                onClick={(e) => {
                  // This button goes with its question: the title of the step takes the focus.
                  const title = e.currentTarget.closest('section')?.querySelector('h3')
                  onChange({ ...step, questions: questions.filter((q) => q !== question) })
                  title?.focus()
                }}
                className={`${CARD_BUTTON} text-warn`}
              >
                Supprimer la question
              </button>
            )}
          </div>
        </div>
      ))}
      {questions.length < MAX_QUESTIONS && (
        <button
          type="button"
          onClick={() => {
            const question = newQuestion()
            setAdded(question.key)
            onChange({ ...step, questions: [...questions, question] })
          }}
          className={BUTTON}
        >
          Ajouter une question
        </button>
      )}
    </div>
  )
}

const RECENT_DAYS = [7, 30, 90] as const
const SOURCES: readonly PersonalSource[] = ['mail', 'calendar']
const PERIODS = Object.entries(CALENDAR_PERIODS) as [CalendarPeriod, string][]
const DOCUMENTS = Array.from({ length: MAX_DOCUMENTS }, (_, i) => i + 1)

function SearchSettings({ step, steps, failure, onChange, personal = [] }: SettingsProps<SearchDraft>) {
  const chosen = step.mode === 'mail' || step.mode === 'calendar' ? step.mode : null
  const words = chosen === null ? null : PERSONAL_SOURCES[chosen]
  /** A source that I may no longer choose stays shown while it is the one of the step. */
  const offered = SOURCES.filter((source) => personal.includes(source) || source === chosen)
  const name = useId()
  const short = questionsOf(steps).flatMap((question, i) =>
    question.kind === 'short' ? [{ ...question, number: i + 1 }] : [],
  )
  const mode = (value: SearchDraft['mode'], label: string, note: string): ReactNode => (
    <label className={`${CHECK} py-1.5`}>
      <input
        type="radio"
        name={name}
        checked={step.mode === value}
        onChange={() => onChange({ ...step, mode: value, baseMode: value === 'recent' ? 'recent' : 'topic' })}
        className={BOX}
      />
      <span>
        <span className="block font-medium">{label}</span>{' '}
        <span className="block text-sm text-pretty text-muted">{note}</span>
      </span>
    </label>
  )

  return (
    <div className="space-y-5">
      {offered.length > 0 && (
        <fieldset>
          <legend className="mb-1 font-semibold">Où chercher</legend>
          <label className={CHECK}>
            <input type="radio" name={`${name}-source`} checked={chosen === null}
              onChange={() => onChange({ ...step, mode: step.baseMode })} className={BOX} />
            Dans des bases
          </label>
          {offered.map((source) => (
            <label key={source} className={CHECK}>
              <input type="radio" name={`${name}-source`} checked={source === chosen}
                disabled={!personal.includes(source)} onChange={() => onChange({ ...step, mode: source })} className={BOX} />
              {PERSONAL_SOURCES[source].where}
            </label>
          ))}
        </fieldset>
      )}
      {chosen === null && <fieldset>
        <legend className="mb-1 font-semibold">Comment chercher</legend>
        {mode('topic', 'Par sujet', 'Exemple : les contrats de nettoyage.')}
        {mode('recent', 'Documents récents', 'Exemple : les procédures ajoutées depuis 30 jours.')}
      </fieldset>}
      {step.mode !== 'recent' ? (
        <>
          <TextField
            label={chosen === null ? 'Texte à chercher' : 'Mots à chercher (facultatif)'}
            value={step.text}
            max={SEARCH_TEXT_MAX}
            hint="Exemple : contrat de nettoyage, préavis et pénalités"
            error={failure?.field === 'text' ? failure.message : null}
            onChange={(text) => onChange({ ...step, text })}
          />
          {short.length > 0 && (
            <fieldset>
              <legend className="font-semibold">Réponses à ajouter au texte cherché</legend>
              <p className={FIELD_HINT}>
                Exemple : la réponse « nettoyage » trouve les contrats de nettoyage.
              </p>
              {short.map(({ key, text, number }) => (
                <label key={key} className={CHECK}>
                  <input
                    type="checkbox"
                    checked={step.questionKeys.includes(key)}
                    onChange={(e) =>
                      onChange({
                        ...step,
                        questionKeys: e.target.checked
                          ? [...step.questionKeys, key]
                          : step.questionKeys.filter((other) => other !== key),
                      })
                    }
                    className={BOX}
                  />
                  <span className="min-w-0 wrap-anywhere">
                    {text.trim() === '' ? `Question ${number}` : text}
                  </span>
                </label>
              ))}
            </fieldset>
          )}
        </>
      ) : (
        <Select
          label="Ajoutés à la base depuis"
          value={String(step.recent_days)}
          onChange={(days) =>
            onChange({
              ...step,
              recent_days: RECENT_DAYS.find((known) => String(known) === days) ?? 30,
            })
          }
          options={RECENT_DAYS.map((days) => [String(days), `${days} jours`])}
          hint="Exemple : 30 jours pour un résumé chaque mois. C'est la date d'ajout à la base qui compte : après avoir branché ou reconnecté un dossier Drive, tous ses documents paraissent récents."
        />
      )}
      {step.mode === 'mail' && (
        <div>
          <Select
            label="Courriels reçus depuis"
            value={step.mailDays === null ? '' : String(step.mailDays)}
            onChange={(days) => onChange({
              ...step, mailDays: RECENT_DAYS.find((known) => String(known) === days) ?? null,
            })}
            options={[[ '', 'Choisir une période' ], ...RECENT_DAYS.map((days): [string, string] => [String(days), `${days} jours`])]}
            hint="Vous verrez la liste avant toute lecture."
          />
          {failure?.field === 'period' && <p role="alert" data-failure="" className="text-danger">{failure.message}</p>}
        </div>
      )}
      {step.mode === 'calendar' && (
        <div>
          <Select
            label="Période de l'agenda"
            value={step.period ?? ''}
            onChange={(period) => onChange({
              ...step, period: PERIODS.find(([known]) => known === period)?.[0] ?? null,
            })}
            options={[['', 'Choisir une période'], ...PERIODS]}
          />
          {failure?.field === 'period' && <p role="alert" data-failure="" className="text-danger">{failure.message}</p>}
        </div>
      )}
      <Select
        label={words?.atMost ?? 'Nombre de documents au plus'}
        value={String(step.max_documents)}
        onChange={(count) => onChange({ ...step, max_documents: Number(count) })}
        options={DOCUMENTS.map((count) => [String(count), String(count)])}
        hint="Exemple : 12 pour comparer une douzaine de contrats."
      />
    </div>
  )
}

function Select({
  label,
  value,
  options,
  onChange,
  hint,
}: {
  label: string
  value: string
  options: readonly (readonly [value: string, label: string])[]
  onChange: (value: string) => void
  hint?: string
}) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-semibold">
        {label}
      </label>
      <div className="w-fit max-w-full">
        <select
          id={id}
          value={value}
          aria-describedby={hint === undefined ? undefined : `${id}-hint`}
          onChange={(e) => onChange(e.target.value)}
          className={FIELD}
        >
          {options.map(([option, text]) => (
            <option key={option} value={option}>
              {text}
            </option>
          ))}
        </select>
      </div>
      {hint !== undefined && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-pretty text-muted">
          {hint}
        </p>
      )}
    </div>
  )
}
