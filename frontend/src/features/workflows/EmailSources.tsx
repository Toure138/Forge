import type { EmailSource } from '../../lib/api'
import { BUTTON } from '../agents/styles'
import type { useEmailSources } from './useEmailSources'

export function EmailSources({ sources, viewer }: { sources: EmailSource[]; viewer: ReturnType<typeof useEmailSources> }) {
  if (sources.length === 0) return null
  return (
    <section className="space-y-3 border-t border-line pt-4" aria-label="Sources des courriels">
      <h3 className="font-bold">Sources des courriels</h3>
      <ul className="space-y-2">
        {sources.map(source => (
          <li key={source.n}>
            <button type="button" className="min-h-11 w-full rounded-lg bg-control px-4 py-2 text-left text-sm font-medium wrap-anywhere hover:bg-control-hover" onClick={event => void viewer.open(source.n, event.currentTarget)}>
              [{source.n}] {source.subject || '(sans objet)'} — {source.sender}, {new Date(source.date).toLocaleString('fr-FR')}
            </button>
          </li>
        ))}
      </ul>
      {viewer.opened !== null && (
        <div ref={viewer.panel} tabIndex={-1} role="region" aria-label="Passage du courriel" className="space-y-3 rounded-lg border border-line p-4 outline-none">
          <button type="button" className={BUTTON} onClick={viewer.close}>Fermer la source</button>
          {viewer.opened.view === null ? <p role="status">Lecture du courriel…</p>
            : viewer.opened.view.source === null ? <p role="status">Ce courriel n'est plus disponible.</p>
            : <div className="space-y-2 wrap-anywhere">
                <p className="font-semibold">{viewer.opened.view.source.subject}</p>
                <p>{viewer.opened.view.source.sender} — {new Date(viewer.opened.view.source.date).toLocaleString('fr-FR')}</p>
                <p className="whitespace-pre-wrap">{viewer.opened.view.source.text}</p>
              </div>}
        </div>
      )}
    </section>
  )
}
