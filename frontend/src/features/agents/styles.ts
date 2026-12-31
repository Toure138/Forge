/** Classes shared by the screens (spec 009, P7, then spec 046, P1): the theme's colours only. */

const PILL =
  'inline-flex min-h-11 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-full px-4 text-[0.9375rem] whitespace-nowrap disabled:cursor-default'

export const BUTTON = `${PILL} bg-control font-medium hover:bg-control-hover disabled:text-muted disabled:hover:bg-control`

/** An action that takes something away: the same button, its words in the colour of a warning. */
export const DANGER_BUTTON = `${BUTTON} text-warn`

export const MAIN_BUTTON = `${PILL} bg-brand font-semibold text-on-brand hover:bg-brand-hover disabled:bg-control disabled:text-muted`

/** The decision asked in the middle of a conversation, apart from « Envoyer ». */
/** In the bar of the message field, with its name at every width (spec 050, FR-3). */
export const BAR_BUTTON =
  'inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full bg-control px-3 text-[0.9375rem] font-medium hover:bg-control-hover aria-expanded:bg-control-hover'
export const BAR_ICON = 'size-4 hidden @lg:block'

export const DARK_BUTTON = `${PILL} bg-ink font-semibold text-page hover:bg-muted disabled:bg-control disabled:text-muted`

const SMALL =
  'inline-flex min-h-9 shrink-0 cursor-pointer items-center justify-center gap-1.5 rounded-full px-3.5 text-sm font-medium whitespace-nowrap disabled:cursor-default pointer-coarse:min-h-11'

/** In a row, a table or a confirmation: as high as a finger needs on a touch screen only. */
export const SMALL_BUTTON = `${SMALL} bg-control hover:bg-control-hover disabled:text-muted disabled:hover:bg-control`

/** Beside something to read, as « Copier » under an answer. */
export const QUIET_BUTTON = `${SMALL} text-muted hover:bg-control hover:text-ink`

/** What takes something away, asked for a first time: seen, never the loudest of its row. */
export const QUIET_DANGER = `${SMALL} text-danger hover:bg-control disabled:text-muted`

/** The same, confirmed. */
export const CONFIRM_DANGER = `${SMALL} bg-danger text-page disabled:opacity-50`

/** Any other decision to confirm. */
export const CONFIRM_BUTTON = `${SMALL} bg-ink text-page hover:bg-muted disabled:opacity-50`

export const SMALL_FIELD =
  'min-h-9 min-w-0 rounded-md border border-edge bg-field px-2.5 text-sm disabled:text-muted pointer-coarse:min-h-11'

export const BADGE =
  'inline-block shrink-0 rounded-full bg-control px-2 py-0.5 text-xs font-medium whitespace-nowrap'

export const ROUND_BUTTON =
  'grid size-11 shrink-0 cursor-pointer place-items-center rounded-full bg-control hover:bg-control-hover'

export const FIELD =
  'w-full min-w-0 rounded-md border border-edge bg-field px-3.5 py-2.5 focus-visible:-outline-offset-1 disabled:text-muted'

export const FIELD_LABEL = 'mb-1.5 flex items-baseline justify-between gap-3 font-semibold'

export const FIELD_HINT = 'text-sm font-normal text-muted'

/** One of a few views or steps (`aria-pressed`). */
export const TOGGLE =
  'min-h-12 cursor-pointer border-b-3 border-transparent font-semibold text-muted hover:text-ink aria-pressed:border-brand aria-pressed:text-ink'

/** On a phone, what an open `SidePane` covers is neither seen, read nor reached by the keyboard. */
export function coveredBy(open: boolean): string {
  return open ? 'max-split:invisible' : ''
}
