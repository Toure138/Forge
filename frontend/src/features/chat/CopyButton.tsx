import { useState } from 'react'
import { QUIET_BUTTON } from '../agents/styles'

interface Props {
  /** Copied as it is. A function if it takes some work: asked only when it is copied. */
  text: string | (() => string)
  label?: string
  /** Heard after the label, when several texts can be copied: « le code SQL ». */
  subject?: string
}

export function CopyButton({ text, label = 'Copier', subject }: Props) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    setState('idle')
    try {
      await navigator.clipboard.writeText(typeof text === 'string' ? text : text())
      setState('copied')
    } catch {
      // Refused by the browser, or absent (a page without HTTPS).
      setState('failed')
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-y-1">
      <button type="button" onClick={() => void copy()} className={`${QUIET_BUTTON} relative`}>
        <span>
          {label} {subject !== undefined && <span className="sr-only">{subject}</span>}
        </span>
      </button>
      {state === 'failed' ? (
        <p role="alert" className="pl-3 text-sm text-danger">
          La copie a échoué. Sélectionnez le texte pour le copier vous-même.
        </p>
      ) : (
        <p role="status" className="text-sm text-muted not-empty:pl-3">
          {state === 'copied' && 'Texte copié.'}
        </p>
      )}
    </div>
  )
}
