import type { Origin } from '../../lib/api'
import { driveOpenUrl } from '../../lib/drive'

/** Its page on data.gouv.fr, whose address was checked by Forge; or in Drive, on the only address
 * that the interface makes itself (ADR-0007). */
export function OriginLink({ origin }: { origin: Origin }) {
  if (origin.source === 'google_drive') {
    const url = driveOpenUrl(origin.file_id)
    if (url === null) return null
    return (
      <a
        href={url.href}
        target="_blank"
        rel="noopener noreferrer"
        referrerPolicy="no-referrer"
        className="inline-block py-1 text-sm underline pointer-coarse:py-3"
      >
        Ouvrir dans Drive
        <span className="sr-only"> : {origin.name}</span>
      </a>
    )
  }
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
