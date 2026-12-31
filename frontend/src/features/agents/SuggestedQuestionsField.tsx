import { type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { formatCounter } from '../../lib/format'
import { Icon } from '../layout/Icon'
import { QUESTIONS_MAX, QUESTION_MAX } from './agentDraft'
import { BUTTON, FIELD, FIELD_HINT, ROUND_BUTTON } from './styles'

/** The questions that begin a conversation with the agent (spec 015, FR-17). */
export function SuggestedQuestionsField({
  value,
  onChange,
  error,
}: {
  value: readonly string[]
  onChange: (questions: string[]) => void
  error: ReactNode
}) {
  const hintId = useId()
  const fields = useRef<HTMLUListElement>(null)
  const add = useRef<HTMLButtonElement>(null)
  /** What the last button pressed leaves to be focused. */
  const [focusOn, setFocusOn] = useState<{ target: 'last' | 'add' } | null>(null)
  useEffect(() => {
    if (focusOn?.target === 'add') add.current?.focus()
    if (focusOn?.target === 'last') {
      fields.current?.querySelector<HTMLInputElement>('li:last-child input')?.focus()
    }
  }, [focusOn])

  return (
    <fieldset aria-describedby={hintId} className="min-w-0">
      <legend className="mb-1.5 flex w-full items-baseline justify-between gap-3 font-semibold">
        Questions suggérées
        <span className={FIELD_HINT}>{formatCounter(value.length, QUESTIONS_MAX)}</span>
      </legend>
      <p id={hintId} className="mb-2.5 text-sm text-pretty text-muted">
        Ces questions sont visibles par toutes les personnes qui utilisent l'assistant.
      </p>
      <ul ref={fields} className="space-y-2">
        {value.map((question, i) => (
          // The fields hold nothing of their own: their place is enough to tell them apart.
          <li key={i} className="flex items-center gap-2">
            <input
              type="text"
              autoComplete="off"
              aria-label={`Question ${i + 1}`}
              maxLength={QUESTION_MAX}
              value={question}
              onChange={(e) => onChange(value.with(i, e.target.value))}
              className={FIELD}
            />
            <button
              type="button"
              aria-label={`Retirer la question ${i + 1}`}
              onClick={() => {
                onChange(value.toSpliced(i, 1))
                setFocusOn({ target: 'add' })
              }}
              className={ROUND_BUTTON}
            >
              <Icon name="close" />
            </button>
          </li>
        ))}
      </ul>
      {error}
      {value.length < QUESTIONS_MAX && (
        <button
          ref={add}
          type="button"
          onClick={() => {
            onChange([...value, ''])
            setFocusOn({ target: 'last' })
          }}
          className={`${BUTTON} ${value.length > 0 ? 'mt-2.5' : ''}`}
        >
          <Icon name="add" />
          Ajouter une question
        </button>
      )}
    </fieldset>
  )
}
