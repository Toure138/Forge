import type { MouseEvent } from 'react'
import { BUTTON } from '../agents/styles'

interface Props {
  expanded: boolean
  onToggle: () => void
  /** The number of lines, all of them. */
  lines: number
  /** Ends its accessible name, without its article: « tableau 1 ». */
  subject: string
}

/** Unfolds a long block, or reduces it again. */
export function ShowAllButton({ expanded, onToggle, lines, subject }: Props) {
  const toggle = (e: MouseEvent<HTMLButtonElement>) => {
    const button = e.currentTarget
    onToggle()
    // Once reduced, the button is far above. `scrollIntoView` is absent from jsdom.
    if (expanded) requestAnimationFrame(() => button.scrollIntoView?.({ block: 'nearest' }))
  }
  return (
    <button
      type="button"
      aria-expanded={expanded}
      onClick={toggle}
      className={`${BUTTON} relative`}
    >
      <span>
        {expanded ? 'Réduire' : `Tout afficher (${lines} lignes)`}{' '}
        <span className="sr-only">
          {expanded ? 'le' : 'du'} {subject}
        </span>
      </span>
    </button>
  )
}
