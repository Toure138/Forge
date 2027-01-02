import { useId } from 'react'
import type { AttachmentLevel as Level } from '../../lib/api'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'
import { BUTTON } from '../agents/styles'

export const CONFIDENTIAL_HINT =
  'Confidentiel : ce fichier ne sera lu que par les modèles que votre organisation permet pour les documents confidentiels.'

const LEVELS: readonly Level[] = ['standard', 'confidential']

interface Props {
  /** Of whom: its name (untrusted, plain text), or « les 3 fichiers ». */
  name: string
  level: Level | null
  onChoose: (level: Level) => void
  disabled: boolean
}

/**
 * The level of a file, always chosen by the person (spec 017, FR-9): choosing it attaches the file,
 * in one gesture (spec 047, FR-12).
 */
export function AttachmentLevel({ name, level, onChoose, disabled }: Props) {
  const id = useId()
  return (
    <div role="group" aria-label={`Joindre ${name} comme`} className="flex flex-wrap gap-2">
      {LEVELS.map((value) => (
        <button
          key={value}
          type="button"
          aria-pressed={level === value}
          aria-describedby={value === 'confidential' ? id : undefined}
          // Not `disabled` while it is sent: the focus would be lost.
          aria-disabled={disabled}
          onClick={() => !disabled && onChoose(value)}
          className={`${BUTTON} aria-disabled:cursor-default aria-disabled:text-muted aria-pressed:outline-2 aria-pressed:-outline-offset-2 aria-pressed:outline-ink`}
        >
          {LEVEL_LABELS[value]}
        </button>
      ))}
      <span id={id} className="sr-only">
        {CONFIDENTIAL_HINT}
      </span>
    </div>
  )
}
