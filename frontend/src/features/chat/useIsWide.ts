import { useSyncExternalStore } from 'react'

/** `--breakpoint-split` of `index.css`: from here, the sources open beside the answer. */
export const WIDE_FROM = '51.25rem'

const screen = () => matchMedia(`(min-width: ${WIDE_FROM})`)

function subscribe(onChange: () => void) {
  const query = screen()
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

/**
 * Whether the screen is as large as the classes `split:` ask for. Only for what the style cannot
 * do: a list hidden behind a passage must also leave the keyboard and screen readers.
 */
export function useIsWide(): boolean {
  return useSyncExternalStore(subscribe, () => screen().matches)
}
