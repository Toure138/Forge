import { type ReactNode, useId, useState } from 'react'
import type { AssistantDraft } from '../../lib/api'
import {
  DESCRIPTION_MAX,
  INSTRUCTIONS_MAX,
  NAME_MAX,
  QUESTIONS_MAX,
  QUESTION_MAX,
} from '../agents/agentDraft'
import { BUTTON, FIELD, FIELD_LABEL, MAIN_BUTTON } from '../agents/styles'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { useArrival } from './useArrival'

interface Props {
  orgId: string
  draft: AssistantDraft
  busy: boolean
  /** After a trial: its name and what to do next. */
  compact: boolean
  /** To give the file that a trial needs; null: it is there, or none is needed. */
  files: ReactNode
  onSave: (draft: AssistantDraft) => Promise<boolean>
  onTry: (question: string) => void
  onMake: () => void
}

/**
 * The assistant proposed (spec 049, FR-5, FR-6): what it will do, read and ask, to change, try or
 * keep. Nothing exists before « Créer mon assistant »; it is then private.
 */
export function AssistantCard({
  orgId,
  draft,
  busy,
  compact,
  files,
  onSave,
  onTry,
  onMake,
}: Props) {
  const title = useArrival<HTMLHeadingElement>()
  const [isEditing, setIsEditing] = useState(false)
  const readsBases = draft.source === 'knowledge_bases'
  const canTry = !busy && (readsBases ? draft.knowledge_base_ids.length > 0 : files === null)
  const press = (act: () => void) => () => {
    if (!busy) act()
  }

  if (isEditing) {
    return (
      <EditedCard
        draft={draft}
        busy={busy}
        onCancel={() => setIsEditing(false)}
        onSave={async (changed) => {
          if (await onSave(changed)) setIsEditing(false)
        }}
      />
    )
  }
  return (
    <div className="space-y-4 rounded-xl border border-edge p-4 split:p-5">
      <h2
        ref={title}
        tabIndex={-1}
        className="scroll-my-6 text-[1.3125rem] leading-snug font-bold wrap-anywhere outline-none"
      >
        {draft.name}
      </h2>
      {!compact && (
        <dl className="space-y-3">
          <Part title="Ce qu'il fera">
            <p className="whitespace-pre-wrap">{draft.description || draft.instructions}</p>
          </Part>
          <Part title="Ce qu'il pourra consulter">
            {readsBases ? (
              <Bases
                orgId={orgId}
                selected={draft.knowledge_base_ids}
                busy={busy}
                onChange={(ids) => void onSave({ ...draft, knowledge_base_ids: ids })}
              />
            ) : (
              <p>Le fichier que vous joindrez, et rien d'autre.</p>
            )}
          </Part>
          <Part title="Ce qu'il vous demandera avant d'agir">
            <p>
              {readsBases ? '' : 'Votre fichier, à chaque discussion. '}
              Il répond seulement : il ne modifie et n'envoie rien.
            </p>
          </Part>
        </dl>
      )}
      {files}
      {canTry && draft.suggested_questions.length > 0 && (
        <ul aria-label="Questions à essayer" className="flex flex-wrap gap-2">
          {draft.suggested_questions.map((question) => (
            <li key={question} className="max-w-full">
              <button
                type="button"
                onClick={press(() => onTry(question))}
                className="min-h-11 max-w-full cursor-pointer rounded-full border border-line px-4 py-2 text-left text-[0.9375rem] text-balance wrap-anywhere hover:bg-control"
              >
                {question}
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          aria-disabled={busy}
          onClick={press(onMake)}
          className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
        >
          Créer mon assistant
        </button>
        <button
          type="button"
          aria-disabled={busy}
          onClick={press(() => setIsEditing(true))}
          className={BUTTON}
        >
          Modifier
        </button>
      </div>
    </div>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-sm font-semibold text-muted">{title}</dt>
      <dd className="wrap-anywhere text-pretty">{children}</dd>
    </div>
  )
}

/** Only those that I can read are offered; the server checks them again. */
function Bases({
  orgId,
  selected,
  busy,
  onChange,
}: {
  orgId: string
  selected: readonly string[]
  busy: boolean
  onChange: (ids: string[]) => void
}) {
  const bases = useKnowledgeBases(orgId)
  return (
    <KnowledgeBasePicker
      state={bases.state}
      selected={selected}
      onChange={onChange}
      disabled={busy}
      purpose="agent"
    />
  )
}

function EditedCard({
  draft,
  busy,
  onSave,
  onCancel,
}: {
  draft: AssistantDraft
  busy: boolean
  onSave: (draft: AssistantDraft) => Promise<void>
  onCancel: () => void
}) {
  const [name, setName] = useState(draft.name)
  const [description, setDescription] = useState(draft.description)
  const [instructions, setInstructions] = useState(draft.instructions)
  const [source, setSource] = useState(draft.source)
  const [questions, setQuestions] = useState(draft.suggested_questions.join('\n'))
  const id = useId()
  const isReady = name.trim() !== '' && !busy

  return (
    <form
      aria-label="Modifier l'assistant"
      className="space-y-4 rounded-xl border border-edge p-4 split:p-5"
      onSubmit={(e) => {
        e.preventDefault()
        if (!isReady) return
        const asked = questions.split('\n').map((line) => line.trim().slice(0, QUESTION_MAX))
        void onSave({
          name,
          description,
          instructions,
          source,
          knowledge_base_ids: source === 'file' ? [] : draft.knowledge_base_ids,
          suggested_questions: [...new Set(asked)]
            .filter((line) => line !== '')
            .slice(0, QUESTIONS_MAX),
        })
      }}
    >
      <div>
        <label htmlFor={`${id}-name`} className={FIELD_LABEL}>
          Nom
        </label>
        <input
          id={`${id}-name`}
          autoFocus
          autoComplete="off"
          maxLength={NAME_MAX}
          value={name}
          onChange={(e) => setName(e.target.value)}
          className={FIELD}
        />
      </div>
      <Text
        id={`${id}-description`}
        label="Ce qu'il fera"
        max={DESCRIPTION_MAX}
        rows={2}
        value={description}
        onChange={setDescription}
      />
      <Text
        id={`${id}-instructions`}
        label="Ses consignes"
        max={INSTRUCTIONS_MAX}
        rows={6}
        value={instructions}
        onChange={setInstructions}
      />
      <fieldset>
        <legend className={FIELD_LABEL}>Ce qu'il pourra consulter</legend>
        {(
          [
            ['file', 'Le fichier que je joindrai'],
            ['knowledge_bases', 'Mes documents enregistrés'],
          ] as const
        ).map(([value, label]) => (
          <label key={value} className="flex min-h-11 cursor-pointer items-center gap-3">
            <input
              type="radio"
              name={`${id}-source`}
              checked={source === value}
              onChange={() => setSource(value)}
              className="size-5"
            />
            {label}
          </label>
        ))}
      </fieldset>
      <Text
        id={`${id}-questions`}
        label="Questions pour commencer, une par ligne"
        rows={3}
        value={questions}
        onChange={setQuestions}
      />
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={!isReady}
          className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
        >
          Enregistrer
        </button>
        <button type="button" onClick={onCancel} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}

function Text({
  id,
  label,
  rows,
  max,
  value,
  onChange,
}: {
  id: string
  label: string
  rows: number
  max?: number
  value: string
  onChange: (value: string) => void
}) {
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        {label}
      </label>
      <textarea
        id={id}
        rows={rows}
        maxLength={max}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      />
    </div>
  )
}
