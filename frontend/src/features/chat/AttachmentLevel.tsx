import { useId } from 'react'
import type { AttachmentLevel as Level } from '../../lib/api'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'

export const CONFIDENTIAL_HINT =
  'Confidentiel : ce fichier ne sera lu que par les modèles que votre organisation permet pour les documents confidentiels.'

const LEVELS: readonly Level[] = ['standard', 'confidential']

interface Props {
  /** Of whom: its name (untrusted, plain text). */
  name: string
  level: Level | null
  onChange: (level: Level) => void
  disabled: boolean
}

/** Spec 017, FR-9: the level of a file, always chosen by the person, before it is sent. */
export function AttachmentLevel({ name, level, onChange, disabled }: Props) {
  const id = useId()
  return (
    <fieldset aria-describedby={`${id}-hint`} disabled={disabled} className="min-w-0">
      <legend className="sr-only">{`Niveau de ${name}`}</legend>
      <div className="flex flex-wrap gap-x-5">
        {LEVELS.map((value) => (
          <label
            key={value}
            className="flex min-h-11 cursor-pointer items-center gap-2 text-[0.9375rem] has-disabled:cursor-default"
          >
            <input
              type="radio"
              name={id}
              value={value}
              checked={level === value}
              onChange={() => onChange(value)}
              className="size-4.5 accent-brand"
            />
            {LEVEL_LABELS[value]}
          </label>
        ))}
      </div>
      {/* On the screen once it is chosen; a screen reader has it from the start. */}
      <p
        id={`${id}-hint`}
        className={level === 'confidential' ? 'text-sm text-pretty text-muted' : 'sr-only'}
      >
        {CONFIDENTIAL_HINT}
      </p>
    </fieldset>
  )
}
