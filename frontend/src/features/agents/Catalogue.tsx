import { Fragment, type ReactNode } from 'react'
import { messageFor } from '../../lib/errors'
import { SidePane } from './SidePane'
import { BUTTON } from './styles'

/** What a list of agents needs to know of the screen around it. */
export interface CatalogueView {
  query: string
  /** The agent chosen; without it, or when it is filtered out, the first one is shown. */
  selected: string | null
  onSelect: (id: string) => void
  /** Its sheet is open (phone). */
  sheetOpen: boolean
  onCloseSheet: () => void
}

interface RowProps {
  name: string
  /** What it is, when it is not an agent: « Workflow » (spec 018). */
  tag?: string
  detail: string
  side: string
  /** Which of the two texts tells something to look at. */
  warn?: 'detail' | 'side'
  current: boolean
  onOpen: () => void
  /** A second button, beside the one that opens the sheet. */
  action?: ReactNode
}

/** One agent of a list: opens its sheet. Its texts are untrusted: React text only. */
export function AgentRow({
  name,
  tag,
  detail,
  side,
  warn,
  current,
  onOpen,
  action,
}: RowProps) {
  return (
    // On a phone, the action goes under: beside, it would leave no room for the name. In a narrow
    // list, phone or not, the name has the whole width; the tag and the side go where there is room.
    <li
      className={`@container flex items-center gap-x-2 gap-y-1.5 max-split:flex-wrap ${action ? 'max-split:pb-2.5' : ''}`}
    >
      <button
        type="button"
        aria-current={current}
        onClick={onOpen}
        className="flex min-h-17 min-w-0 flex-1 max-split:basis-full cursor-pointer items-center justify-between gap-5 rounded-lg px-3.5 py-2.5 text-left hover:bg-control/50 aria-[current=true]:bg-control @max-md:flex-wrap @max-md:content-center @max-md:items-baseline @max-md:justify-start @max-md:gap-x-3 @max-md:gap-y-0.5"
      >
        <span className="min-w-0 @max-md:contents">
          <span className="flex items-center gap-x-2.5 @max-md:basis-full @max-md:flex-wrap">
            <span className="text-[1.0625rem] font-semibold @max-md:line-clamp-2 @max-md:wrap-anywhere @md:truncate">
              {name}
            </span>{' '}
            {tag !== undefined && (
              <span className="shrink-0 rounded border border-line px-1.5 text-[0.8125rem] text-muted">
                {tag}
              </span>
            )}
          </span>{' '}
          {detail !== '' && (
            <span
              className={`block min-w-0 text-[0.9375rem] ${warn === 'detail' ? 'text-pretty text-warn' : 'truncate text-muted'}`}
            >
              {detail}
            </span>
          )}
        </span>{' '}
        {side !== '' && (
          <span className={`shrink-0 text-sm ${warn === 'side' ? 'text-warn' : 'text-muted'}`}>
            {side}
          </span>
        )}
      </button>
      {action}
    </li>
  )
}

export interface Fact {
  term: string
  value: string
  warn?: boolean
}

export function Facts({ facts }: { facts: readonly Fact[] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-3 text-[0.9375rem]">
      {facts.map(({ term, value, warn }) => (
        <Fragment key={term}>
          <dt className="text-muted">{term}</dt>
          <dd className={`min-w-0 wrap-anywhere ${warn ? 'text-warn' : ''}`}>{value}</dd>
        </Fragment>
      ))}
    </dl>
  )
}

/** The sheet of the agent shown, beside the list; a few words when there is none. */
export function SheetFrame({
  view,
  label = "Fiche de l'assistant",
  children,
}: {
  view: CatalogueView
  label?: string
  children?: ReactNode
}) {
  return (
    <SidePane label={label} open={view.sheetOpen} onClose={view.onCloseSheet}>
      {children ?? (
        <p className="mx-auto max-w-[30ch] py-10 text-center text-muted">
          La fiche de l'assistant s'affichera ici.
        </p>
      )}
    </SidePane>
  )
}

export function ListLoading() {
  return <p className="px-3.5 py-4 text-muted">Chargement des assistants…</p>
}

export function ListFailure({ code, onRetry }: { code: string; onRetry: () => void }) {
  return (
    <div className="space-y-4.5 px-3.5 py-10">
      <div role="alert">
        <h2 className="text-2xl leading-tight font-bold">La liste n'a pas pu être chargée</h2>
        <p className="mt-2 max-w-[46ch] text-muted">{messageFor(code)}</p>
      </div>
      <button type="button" onClick={onRetry} className={BUTTON}>
        Réessayer
      </button>
    </div>
  )
}

/** A part of a list could not be read: the rest stays usable. */
export function PartFailure({
  what,
  code,
  onRetry,
}: {
  /** « Vos workflows ». */
  what: string
  code: string
  onRetry: () => void
}) {
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3 px-3.5">
      <p role="alert" className="text-danger">
        {what} n'ont pas pu être chargés. {messageFor(code)}
      </p>
      <button type="button" onClick={onRetry} className={BUTTON}>
        Réessayer
      </button>
    </div>
  )
}

export function ListEmpty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-3.5 py-10">
      <h2 className="text-2xl leading-tight font-bold">{title}</h2>
      {children !== undefined && <p className="mt-2 max-w-[46ch] text-pretty text-muted">{children}</p>}
    </div>
  )
}

export function NothingFound() {
  return (
    <ListEmpty title="Aucun assistant trouvé">
      Essayez un autre mot, ou regardez dans les autres listes.
    </ListEmpty>
  )
}
