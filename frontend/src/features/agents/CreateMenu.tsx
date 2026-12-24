import { useEffect, useId, useRef, useState } from 'react'
import { Icon } from '../layout/Icon'
import { MAIN_BUTTON } from './styles'

interface Props {
  onAgent: () => void
  /** Null without `workflows:use`: an agent is then the only choice, made at once. */
  onWorkflow: (() => void) | null
}

/**
 * « Créer » (spec 018, FR-1): an agent, or a workflow. The choices are ordinary buttons, shown
 * under this one; the focus goes to the first, and comes back here with Escape.
 */
export function CreateMenu({ onAgent, onWorkflow }: Props) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLButtonElement>(null)
  const first = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    first.current?.focus()
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  if (onWorkflow === null) {
    return (
      <button type="button" onClick={onAgent} className={MAIN_BUTTON}>
        Créer
      </button>
    )
  }
  return (
    <div
      ref={root}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !open) return
        setOpen(false)
        opener.current?.focus()
      }}
      onBlur={(e) => {
        if (e.relatedTarget !== null && !e.currentTarget.contains(e.relatedTarget)) setOpen(false)
      }}
      className="relative shrink-0"
    >
      <button
        ref={opener}
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((shown) => !shown)}
        className={MAIN_BUTTON}
      >
        Créer
        <Icon name="down" />
      </button>
      {open && (
        <div
          id={id}
          role="group"
          aria-label="Que voulez-vous créer ?"
          className="absolute top-full right-0 z-10 mt-2 w-76 max-w-[calc(100vw-2rem)] rounded-lg border border-line bg-page p-1.5 shadow-md"
        >
          <button ref={first} type="button" onClick={onAgent} className={CHOICE}>
            <span className="block font-semibold">Agent simple</span>{' '}
            <span className="block text-sm text-pretty text-muted">
              Il répond à vos questions à partir de vos documents.
            </span>
          </button>
          <button type="button" onClick={onWorkflow} className={CHOICE}>
            <span className="block font-semibold">Workflow</span>{' '}
            <span className="block text-sm text-pretty text-muted">
              Il refait la même tâche, étape par étape.
            </span>
          </button>
        </div>
      )}
    </div>
  )
}

const CHOICE = 'block w-full cursor-pointer rounded-md px-3 py-2.5 text-left hover:bg-control'
