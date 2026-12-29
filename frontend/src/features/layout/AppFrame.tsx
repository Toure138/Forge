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

function focus(ref: RefObject<HTMLElement | null>): void {
  ref.current?.focus()
}

/**
 * The signed-in application (spec 009, P7): the menu on the side, the screen beside it. Below
 * `wide`, the menu opens over the screen, which is inert meanwhile; Escape, its « Fermer »
 * button, the backdrop or a choice closes it, and the focus goes back to the button that opened it.
 * `account` comes before the sections in the page, though shown below them: Tab goes from the
 * selected section to its content (WAI-ARIA tabs).
 */
export function AppFrame({ switcher, account, children }: Props) {
  const [open, setOpen] = useState(false)
  const [sections, setSections] = useState<HTMLElement | null>(null)
  const [focusRequest, setFocusRequest] = useState(0)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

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

  const menu = useMemo(
    () => ({
      open,
      show: () => setOpen(true),
      close: () => setOpen(false),
      buttonRef,
      focusButton: () => setFocusRequest((count) => count + 1),
      sections,
    }),
    [open, sections],
  )

  return (
    <AppMenuContext value={menu}>
      <div className="flex h-dvh overflow-hidden">
        <nav
          aria-label="Menu principal"
          className={`theme-dark flex w-64 shrink-0 flex-col gap-5.5 overflow-y-auto bg-menu px-3.5 py-5 text-[0.9375rem] leading-tight text-ink max-wide:fixed max-wide:inset-y-0 max-wide:left-0 max-wide:z-30 max-wide:w-[min(18.75rem,86vw)] ${open ? '' : 'max-wide:hidden'}`}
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
          </div>
          {switcher}
          <div className="order-last mt-auto border-t border-ink/25 pt-3">{account}</div>
          <div ref={setSections} className="flex flex-col gap-5.5" />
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
