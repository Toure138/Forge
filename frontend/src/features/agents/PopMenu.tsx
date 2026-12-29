import { type ReactNode, useEffect, useId, useRef, useState } from 'react'

interface Props {
  /** What the button shows; `buttonLabel` names it when it shows an icon only. */
  button: ReactNode
  buttonLabel?: string
  buttonClass: string
  /** Of the group of choices. */
  label: string
  /** `choose` closes the menu, gives the focus back to its button, then acts. */
  children: (choose: (action: () => void) => () => void) => ReactNode
}

/**
 * Ordinary buttons shown under another one. The focus goes to the first; Escape gives it back, and
 * leaving them closes them.
 */
export function PopMenu({ button, buttonLabel, buttonClass, label, children }: Props) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    panel.current?.querySelector('button')?.focus()
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  const choose = (action: () => void) => () => {
    setOpen(false)
    opener.current?.focus()
    action()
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
        aria-label={buttonLabel}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((shown) => !shown)}
        className={buttonClass}
      >
        {button}
      </button>
      {open && (
        <div
          ref={panel}
          id={id}
          role="group"
          aria-label={label}
          className="absolute top-full right-0 z-10 mt-2 w-max max-w-[min(19rem,calc(100vw-2rem))] min-w-52 rounded-lg border border-line bg-page p-1.5 shadow-md"
        >
          {children(choose)}
        </div>
      )}
    </div>
  )
}

export const MENU_CHOICE =
  'block min-h-11 w-full cursor-pointer rounded-md px-3 py-2.5 text-left hover:bg-control'
