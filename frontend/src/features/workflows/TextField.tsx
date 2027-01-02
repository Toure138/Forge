import { useId, useState } from 'react'
import { formatCounter } from '../../lib/format'
import { FIELD, FIELD_HINT, FIELD_LABEL } from '../agents/styles'

interface Props {
  /** Plain text: the label of an answer is a question written by a user. */
  label: string
  value: string
  max: number
  /** A longer text is kept as typed, for the screen to refuse: never cut without a word. */
  keepsAll?: boolean
  onChange: (value: string) => void
  /** Several lines, this many to begin with. */
  rows?: number
  optional?: boolean
  /** An example, or what the field is for. */
  hint?: string
  /** Why nothing was sent: read with the field, which `data-failure` lets the screen focus. */
  error?: string | null
  /** Takes the focus when it appears. */
  autoFocus?: boolean
}

/** A text to write, with its length, its example and its error. */
export function TextField({
  label,
  value,
  max,
  keepsAll = false,
  onChange,
  rows,
  optional = false,
  hint: given,
  error = null,
  autoFocus = false,
}: Props) {
  const id = useId()
  // A field that comes filled needs no example; one that is being filled keeps it, and does not move.
  const [cameFilled] = useState(value !== '')
  const hint = cameFilled && given?.startsWith('Exemple : ') ? undefined : given
  const described = [hint !== undefined && `${id}-hint`, error !== null && `${id}-error`]
  const field = {
    id,
    value,
    maxLength: keepsAll ? undefined : max,
    autoComplete: 'off',
    autoFocus,
    'aria-invalid': error !== null,
    'aria-required': !optional,
    'aria-describedby': described.filter(Boolean).join(' ') || undefined,
    'data-failure': error === null ? undefined : '',
  }
  return (
    <div>
      <div className={FIELD_LABEL}>
        <label htmlFor={id} className="min-w-0 wrap-anywhere">
          {label}
          {optional && <span className={FIELD_HINT}> (facultatif)</span>}
        </label>
        <span className={`${FIELD_HINT} shrink-0`}>{formatCounter(value.length, max)}</span>
      </div>
      {rows === undefined ? (
        <input
          {...field}
          type="text"
          onChange={(e) => onChange(e.target.value)}
          className={FIELD}
        />
      ) : (
        <textarea
          {...field}
          rows={rows}
          onChange={(e) => onChange(e.target.value)}
          className={`${FIELD} resize-y leading-relaxed`}
        />
      )}
      {hint !== undefined && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-pretty text-muted">
          {hint}
        </p>
      )}
      {error !== null && (
        <p id={`${id}-error`} role="alert" className="mt-1.5 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
