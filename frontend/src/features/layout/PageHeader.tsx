import type { ReactNode } from 'react'
import { Icon } from './Icon'
import { useAppMenu } from './useAppMenu'

/** The bar at the top of a screen: on a phone, the button of the menu comes first. */
export function PageHeader({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <header
      className={`flex min-h-19 shrink-0 items-center gap-3 border-b border-line px-4 py-3 split:px-7 ${className}`}
    >
      <MenuButton />
      {children}
    </header>
  )
}

function MenuButton() {
  const menu = useAppMenu()
  if (menu === null) return null
  return (
    <button
      ref={menu.buttonRef}
      type="button"
      aria-label="Ouvrir le menu"
      aria-expanded={menu.open}
      onClick={menu.show}
      className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-control hover:bg-control-hover wide:hidden"
    >
      <Icon name="menu" className="size-4.5" />
    </button>
  )
}
