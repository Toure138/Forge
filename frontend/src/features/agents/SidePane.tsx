import { type ReactNode, useEffect, useRef } from 'react'

interface Props {
  label: string
  /** On a phone, the pane lies over the screen while it is open; beside it, it is always shown. */
  open: boolean
  onClose: () => void
  header?: ReactNode
  children: ReactNode
}

/**
 * The right part of the screens of the agents, `--source` of their width as in the chat. On a
 * phone, opening it gives the focus to its « Fermer » button; closing it (button, Escape) gives
 * the focus back to what opened it.
 */
export function SidePane({ label, open, onClose, header, children }: Props) {
  const pane = useRef<HTMLElement>(null)
  const close = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const opener = document.activeElement
    const element = pane.current
    close.current?.focus() // nothing beside the screen: the button is not displayed there
    return () => {
      const active = document.activeElement
      if (active !== document.body && !element?.contains(active)) return
      if (opener instanceof HTMLElement) opener.focus()
    }
  }, [open])

  return (
    <aside
      ref={pane}
      aria-label={label}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose()
      }}
      className={`flex flex-col bg-desk split:absolute split:inset-y-0 split:right-0 split:w-(--source) split:border-l split:border-line max-split:fixed max-split:inset-0 max-split:z-10 ${open ? 'max-split:visible' : 'max-split:hidden'}`}
    >
      <div
        className={`flex min-h-19 shrink-0 items-center gap-3 border-b border-line px-4 py-3 split:px-6 ${header === undefined ? 'split:hidden' : ''}`}
      >
        <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3 gap-y-2">
          {header}
        </div>
        <button
          ref={close}
          type="button"
          onClick={onClose}
          className="min-h-11 shrink-0 cursor-pointer rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover split:hidden"
        >
          Fermer
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-6 split:px-7">
        {children}
      </div>
    </aside>
  )
}
