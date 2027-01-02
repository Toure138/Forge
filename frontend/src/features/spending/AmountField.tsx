import { type RefObject, useId } from 'react'
import { FIELD } from '../agents/styles'

interface Props {
  label: string
  hint?: string
  /** Why it cannot be saved; read with the field. */
  error: string | null
  /** The error is an answer to « Enregistrer », and nothing else tells it. */
  alert?: boolean
  value: string
  onChange: (text: string) => void
  inputRef?: RefObject<HTMLInputElement | null>
}

/** An amount in dollars per month: free text, so that a comma can be typed. */
export function AmountField({ label, hint, error, alert = false, value, onChange, inputRef }: Props) {
  const id = useId()
  const described = [error !== null && `${id}-error`, hint !== undefined && `${id}-hint`]
    .filter(Boolean)
    .join(' ')
  return (
    <div>
      <label htmlFor={id} className="block font-semibold">
        {label}
      </label>
      {hint !== undefined && (
        <p id={`${id}-hint`} className="mt-0.5 text-sm text-pretty text-muted">
          {hint}
        </p>
      )}
      <div className="mt-2 flex items-center gap-2.5">
        <input
          ref={inputRef}
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          value={value}
          aria-invalid={error !== null}
          aria-describedby={described || undefined}
          onChange={(e) => onChange(e.target.value)}
          className={`${FIELD} max-w-32 aria-invalid:border-danger`}
        />
        <span className="shrink-0 text-muted">$ par mois</span>
      </div>
      {error !== null && (
        <p
          id={`${id}-error`}
          role={alert ? 'alert' : undefined}
          className="mt-1.5 text-sm text-pretty text-danger"
        >
          {error}
        </p>
      )}
    </div>
  )
}
