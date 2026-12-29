import { type ReactNode, type RefObject, useId } from 'react'
import { formatCounter } from '../../lib/format'
import { type AgentDraft, DESCRIPTION_MAX, INSTRUCTIONS_MAX, NAME_MAX } from './agentDraft'
import { BUTTON, FIELD, FIELD_HINT, FIELD_LABEL } from './styles'
import { SuggestedQuestionsField } from './SuggestedQuestionsField'

interface StepProps {
  draft: AgentDraft
  onEdit: (patch: Partial<AgentDraft>) => void
}

export function Presentation({
  draft,
  onEdit,
  nameRef,
  nameError,
  questionsError,
}: StepProps & {
  nameRef: RefObject<HTMLInputElement | null>
  nameError: ReactNode
  questionsError: ReactNode
}) {
  const id = useId()
  return (
    <div className="space-y-6">
      <div>
        <label htmlFor={`${id}-name`} className={FIELD_LABEL}>
          Nom
          <span className={FIELD_HINT}>{formatCounter(draft.name.length, NAME_MAX)}</span>
        </label>
        <input
          ref={nameRef}
          id={`${id}-name`}
          type="text"
          autoComplete="off"
          maxLength={NAME_MAX}
          value={draft.name}
          aria-invalid={Boolean(nameError)}
          onChange={(e) => onEdit({ name: e.target.value })}
          className={FIELD}
        />
        {nameError}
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
      <SuggestedQuestionsField
        value={draft.suggestedQuestions}
        onChange={(suggestedQuestions) => onEdit({ suggestedQuestions })}
        error={questionsError}
      />
    </div>
  )
}

export function Instructions({ draft, onEdit }: StepProps) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>
        Instructions
        <span className={FIELD_HINT}>
          {formatCounter(draft.instructions.length, INSTRUCTIONS_MAX)}
        </span>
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
        Facultatives. N'écrivez rien de secret ici.
      </p>
    </div>
  )
}

/** Without « Suivant », a last step has no submit button: Enter sends nothing. */
export function StepButtons({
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
