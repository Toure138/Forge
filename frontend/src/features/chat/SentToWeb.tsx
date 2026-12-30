import type { OutsideUse, WebUse } from '../../lib/api'

/** What left for the web during a Mission, word for word (spec 037, FR-9). Nothing if all stayed. */
export function SentToWeb({ web }: { web: WebUse | null }) {
  if (web === null) return null
  const { searches, sites, not_sent } = web
  if (searches.length === 0 && sites.length === 0 && not_sent === 0) return null
  const counts = [
    counted(searches.length, 'recherche', 'recherches'),
    counted(sites.length, 'site', 'sites'),
  ]
  return (
    <details className="rounded-lg border border-line">
      <summary className="cursor-pointer rounded-lg px-4 py-3 hover:bg-control">
        <span className="font-semibold">Envoyé sur le web : </span>
        <span>{counts.join(', ')}</span>
      </summary>
      <div className="space-y-3 px-4 pb-3">
        <Listed name="Recherches envoyées" texts={searches} />
        <Listed name="Sites lus" texts={sites} />
        {not_sent > 0 && (
          <p>{not_sent > 1 ? `${not_sent} envois n'ont pas été faits.` : "1 envoi n'a pas été fait."}</p>
        )}
      </div>
    </details>
  )
}

/** The calls of an external tool that did not leave (spec 044, FR-10). */
export function NotCalled({ outside }: { outside: OutsideUse | null }) {
  const count = outside?.not_sent ?? 0
  if (count === 0) return null
  return (
    <p>
      {count > 1
        ? `${count} appels à l'outil externe n'ont pas été faits.`
        : "1 appel à l'outil externe n'a pas été fait."}
    </p>
  )
}

function counted(count: number, one: string, many: string): string {
  return `${count} ${count > 1 ? many : one}`
}

function Listed({ name, texts }: { name: string; texts: readonly string[] }) {
  if (texts.length === 0) return null
  return (
    <div>
      <p className="text-sm text-muted">{name}</p>
      <ul aria-label={name} className="list-disc pl-5">
        {texts.map((text, place) => (
          <li key={place} className="wrap-anywhere">
            {text}
          </li>
        ))}
      </ul>
    </div>
  )
}
