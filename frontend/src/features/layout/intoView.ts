/** As a `ref`: what has just opened in the page, like a confirmation under its row, is brought into sight. */
export function intoView(element: HTMLElement | null) {
  // `scrollIntoView` is absent from jsdom.
  element?.scrollIntoView?.({ block: 'nearest' })
}
