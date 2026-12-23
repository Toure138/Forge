/** Classes shared by the screens of the agents (spec 009, P7): the theme's colours only. */

const PILL =
  'inline-flex min-h-11 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-full px-4 text-[0.9375rem] whitespace-nowrap disabled:cursor-default'

export const BUTTON = `${PILL} bg-control font-medium hover:bg-control-hover disabled:text-muted disabled:hover:bg-control`

/** An action that takes something away: the same button, its words in the colour of a warning. */
export const DANGER_BUTTON = `${BUTTON} text-warn`

export const MAIN_BUTTON = `${PILL} bg-brand font-semibold text-on-brand hover:bg-brand-hover disabled:bg-control disabled:text-muted`

/** The decision asked in the middle of a conversation, apart from « Envoyer ». */
export const DARK_BUTTON = `${PILL} bg-ink font-semibold text-page hover:bg-muted disabled:bg-control disabled:text-muted`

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
