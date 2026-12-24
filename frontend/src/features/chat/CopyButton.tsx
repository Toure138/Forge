import { useState } from 'react'
import { BUTTON } from '../agents/styles'

/** Copies `text`, as it is. */
export function CopyButton({ text, label = 'Copier' }: { text: string; label?: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    setState('idle')
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      // Refused by the browser, or absent (a page without HTTPS).
      setState('failed')
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-y-1">
      <button type="button" onClick={() => void copy()} className={BUTTON}>
        {label}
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
