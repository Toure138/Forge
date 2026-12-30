import type { PersonalLine } from '../../lib/personalSources'

/** The emails or the events found, each with its box: only those ticked are read. */
export function PersonalChoice<Line extends PersonalLine>({ found, items, isKept, onToggle }: {
  /** « Courriels trouvés » */
  found: string
  items: readonly Line[]
  isKept: (item: Line) => boolean
  onToggle: (id: string, keep: boolean) => void
}) {
  return (
    <>
      <legend className="font-semibold">{found}</legend>
      <ul className="mt-2 border-t border-line">
        {items.map((item) => (
          <li key={item.id} className="border-b border-line py-3">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                checked={isKept(item)}
                onChange={(event) => onToggle(item.id, event.target.checked)}
              />
              <span className="min-w-0 wrap-anywhere">
                <span className="block font-semibold">{item.title}</span>
                {item.from !== undefined && <span className="block">{item.from}</span>}
                <span className="block text-sm text-muted">{item.when}</span>
                {/* Unticked until I say otherwise (spec 029, FR-9). */}
                {!item.proposed && <span className="block text-sm text-warn">Privé</span>}
              </span>
            </label>
          </li>
        ))}
      </ul>
    </>
  )
}
