import { useContext } from 'react'
import { Icon } from '../layout/Icon'
import { ActivityToggleContext } from './activity'

/** In the header of a discussion (spec 064, FR-6): how many things wait for me. */
export function ActivityButton() {
  const panel = useContext(ActivityToggleContext)
  if (panel === null) return null
  const { open, count, toggle, buttonRef } = panel
  return (
    <button
      ref={buttonRef}
      type="button"
      aria-expanded={open}
      aria-label={count === 0 ? 'Activité' : `Activité, ${count} à valider`}
      title="Activité"
      onClick={toggle}
      className="relative ml-auto grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-control hover:bg-control-hover aria-expanded:bg-control-hover"
    >
      <Icon name="activity" className="size-4.5" />
      {count > 0 && (
        <span
          aria-hidden="true"
          className="absolute -top-1 -right-1 grid h-5 min-w-5 place-items-center rounded-full bg-brand px-1 text-xs font-semibold text-on-brand"
        >
          {count > 9 ? '9+' : count}
        </span>
      )}
    </button>
  )
}
