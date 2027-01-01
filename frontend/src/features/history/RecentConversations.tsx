import { useId, useState } from 'react'
import type { HistoryEntry } from '../../lib/api'
import { Icon } from '../layout/Icon'

interface Props {
  entries: readonly HistoryEntry[]
  /** The one on the screen, if it was opened again. */
  openedId: string | null
  /** The one whose Mission works (spec 059, FR-6). */
  runningId?: string | null
  onOpen: (id: string) => void
}

/**
 * The last conversations, in the menu (spec 016, FR-11, FR-12). A title is what the person wrote:
 * React text only, never in the address nor kept by the browser (FR-14).
 */
export function RecentConversations({ entries, openedId, runningId = null, onOpen }: Props) {
  const [isOpen, setIsOpen] = useState(true)
  const listId = useId()
  if (entries.length === 0) return null
  return (
    <section className="border-t border-ink/15 pt-3">
      <h2>
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={isOpen ? listId : undefined}
          onClick={() => setIsOpen(!isOpen)}
          className="flex min-h-9 w-full cursor-pointer items-center justify-between rounded-lg px-3 text-left text-[0.8125rem] text-muted hover:bg-control/50"
        >
          Récentes
          <Icon name="down" className={isOpen ? 'size-4' : 'size-4 -rotate-90'} />
        </button>
      </h2>
      {isOpen && (
        <ul id={listId} aria-label="Conversations récentes" className="flex flex-col gap-0.5">
          {entries.map(({ id, title }) => (
            <li key={id}>
              <button
                type="button"
                title={title}
                aria-current={id === openedId ? 'true' : undefined}
                onClick={() => onOpen(id)}
                className="flex min-h-11 w-full cursor-pointer items-center gap-2 rounded-lg px-3 text-left text-sm hover:bg-control/50 aria-[current]:bg-control aria-[current]:font-semibold wide:pointer-fine:min-h-8"
              >
                <span className="min-w-0 truncate">{title}</span>
                {id === runningId && (
                  <>
                    <Icon name="running" className="ml-auto size-4 motion-safe:animate-spin" />
                    <span className="sr-only">, mission en cours</span>
                  </>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
