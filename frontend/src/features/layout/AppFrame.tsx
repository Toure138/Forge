import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from 'react'
import { Brand, Icon } from './Icon'
import { AppMenuContext } from './useAppMenu'

interface Props {
  /** The choice of the organization, at the top of the menu. */
  switcher: ReactNode
  /** The user and « Déconnexion », at the bottom of the menu. */
  account: ReactNode
  children: ReactNode
}

/** From here, the menu is beside the screen (`--breakpoint-wide`). */
const WIDE = '(min-width: 68.75rem)'

function focus(ref: RefObject<HTMLElement | null>): void {
  ref.current?.focus()
}

/**
 * The signed-in application (spec 009, P7): the menu on the side, the screen beside it. Below
 * `wide`, the menu opens over the screen, which is inert meanwhile; Escape, its « Fermer »
 * button, the backdrop or a choice closes it, and the focus goes back to the button that opened it.
 * `account` comes before the sections in the page, though shown below them: Tab goes from the
 * selected section to its content (WAI-ARIA tabs). Only the middle scrolls (spec 046, FR-2).
 */
export function AppFrame({ switcher, account, children }: Props) {
  const [open, setOpen] = useState(false)
  const [folded, setFolded] = useState(false)
  const [sections, setSections] = useState<HTMLElement | null>(null)
  const [focusRequest, setFocusRequest] = useState(0)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const foldRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    focus(closeRef)
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    // A wider window shows the menu beside the screen: its button is gone.
    const onResize = () => {
      if (buttonRef.current?.getClientRects().length === 0) setOpen(false)
    }
    document.addEventListener('keydown', onKeyDown)
    window.addEventListener('resize', onResize)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('resize', onResize)
      focus(buttonRef) // of the screen shown now, which a choice may have changed
    }
  }, [open])

  useEffect(() => {
    if (focusRequest > 0) focus(buttonRef)
  }, [focusRequest])

  const wasFolded = useRef(folded)
  useEffect(() => {
    if (wasFolded.current === folded) return
    wasFolded.current = folded
    focus(folded ? buttonRef : foldRef)
  }, [folded])

  const menu = useMemo(
    () => ({
      open,
      folded,
      show: () => {
        if (folded && window.matchMedia(WIDE).matches) setFolded(false)
        else setOpen(true)
      },
      close: () => setOpen(false),
      buttonRef,
      focusButton: () => setFocusRequest((count) => count + 1),
      sections,
    }),
    [open, folded, sections],
  )

  return (
    <AppMenuContext value={menu}>
      <div className="flex h-dvh overflow-hidden">
        <nav
          aria-label="Menu principal"
          className={`theme-dark flex w-64 shrink-0 flex-col bg-menu px-3.5 pt-5 pb-3 text-[0.9375rem] leading-tight text-ink max-wide:fixed max-wide:inset-y-0 max-wide:left-0 max-wide:z-30 max-wide:w-[min(18.75rem,86vw)] ${open ? '' : 'max-wide:hidden'} ${folded ? 'wide:hidden' : ''}`}
        >
          <div className="flex items-center justify-between pl-2.5">
            <Brand />
            {open && (
              <button
                ref={closeRef}
                type="button"
                aria-label="Fermer le menu"
                onClick={() => setOpen(false)}
                className="-my-2 grid size-11 cursor-pointer place-items-center rounded-full hover:bg-control wide:hidden"
              >
                <Icon name="close" className="size-4.5" />
              </button>
            )}
            <button
              ref={foldRef}
              type="button"
              aria-label="Replier le menu"
              title="Replier le menu"
              onClick={() => setFolded(true)}
              className="-my-2 grid size-11 cursor-pointer place-items-center rounded-full hover:bg-control max-wide:hidden"
            >
              <Icon name="fold" className="size-4.5" />
            </button>
          </div>
          <div className="pt-5 pb-3">{switcher}</div>
          <div className="order-last border-t border-ink/25 pt-2">{account}</div>
          {/* The negative margins leave room for the outline of what has the focus. */}
          <div
            ref={setSections}
            className="-mx-1.5 flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-1.5 py-1 [scrollbar-width:thin]"
          />
        </nav>
        {open && (
          <div
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-20 bg-black/55 wide:hidden"
          />
        )}
        <main inert={open} className="flex min-w-0 flex-1 flex-col">
          {children}
        </main>
      </div>
    </AppMenuContext>
  )
}
