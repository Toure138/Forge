import type { PersonalSource } from '../../lib/api'
import { PERSONAL_SOURCES } from '../../lib/personalSources'
import { BUTTON } from '../agents/styles'
import type { PersonalItem, usePersonalSources } from './usePersonalSources'

/** The emails, or the events, that a result cites. */
export function PersonalSources({ source, items, viewer }: {
  source: PersonalSource
  items: (PersonalItem & { n: number })[]
  viewer: ReturnType<typeof usePersonalSources>
}) {
  const words = PERSONAL_SOURCES[source]
  if (items.length === 0) return null
  const opened = viewer.opened
  return (
    <section className="space-y-3 border-t border-line pt-4" aria-label={words.sources}>
      <h3 className="font-bold">{words.sources}</h3>
      <ul className="space-y-2">
        {items.map(({ n, title, detail }) => (
          <li key={n}>
            <button type="button" className="min-h-11 w-full rounded-lg bg-control px-4 py-2 text-left text-sm font-medium wrap-anywhere hover:bg-control-hover" onClick={event => void viewer.open(n, event.currentTarget)}>
              [{n}] {title} — {detail}
            </button>
          </li>
        ))}
      </ul>
      {opened !== null && (
        <div ref={viewer.panel} tabIndex={-1} role="region" aria-label={source === 'mail' ? 'Passage du courriel' : "Passage de l'événement"} className="space-y-3 rounded-lg border border-line p-4 outline-none">
          <button type="button" className={BUTTON} onClick={viewer.close}>Fermer la source</button>
          {opened.item === undefined ? <p role="status">{source === 'mail' ? 'Lecture du courriel…' : "Lecture de l'événement…"}</p>
            : opened.item === null ? <p role="status">{words.gone}</p>
            : <div className="space-y-2 wrap-anywhere">
                <p className="font-semibold">{opened.item.title}</p>
                <p>{opened.item.detail}</p>
                <p className="whitespace-pre-wrap">{opened.item.text}</p>
              </div>}
        </div>
      )}
    </section>
  )
}
