/** jsdom has no `matchMedia`: the least of it, for `(min-width: n rem)`, the only query asked. */
export const LARGE_SCREEN = 1440
export const PHONE = 360

const changes = new EventTarget()
let width = LARGE_SCREEN

export function setScreenWidth(px: number) {
  width = px
  changes.dispatchEvent(new Event('change'))
}

export function fakeMatchMedia(query: string) {
  const rem = /^\(min-width: ([\d.]+)rem\)$/.exec(query)?.[1]
  if (rem === undefined) throw new Error(`Unexpected media query: ${query}`)
  return {
    media: query,
    get matches() {
      return width >= Number(rem) * 16
    },
    addEventListener: changes.addEventListener.bind(changes),
    removeEventListener: changes.removeEventListener.bind(changes),
  }
}
