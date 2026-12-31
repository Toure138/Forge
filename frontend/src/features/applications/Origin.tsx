import type { Origin } from '../../lib/api'

/** Its page on data.gouv.fr: the address was checked by Forge. */
export function OriginLink({ origin }: { origin: Origin }) {
  if (origin.source === 'database' || origin.address === null) return null
  return (
    <a
      href={origin.address}
      target="_blank"
      rel="noreferrer"
      className="inline-block py-1 text-sm underline pointer-coarse:py-3"
    >
      Voir sur data.gouv.fr
      <span className="sr-only"> : {origin.dataset}</span>
    </a>
  )
}
