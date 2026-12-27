import type { DocumentReading, WorkflowReading } from '../../lib/api'

const READING_LABELS: Readonly<Record<DocumentReading, string>> = {
  full: 'lu en entier',
  partial: 'lu en partie',
  unread: 'non lu',
}
const MANY_LABELS: Readonly<Record<DocumentReading, string>> = {
  full: 'lus en entier',
  partial: 'lus en partie',
  unread: 'non lus',
}

interface Props {
  /** The name of the list. */
  label: string
  heading?: string
  documents: readonly WorkflowReading[]
  /** Unfolded from the start. */
  open: boolean
}

/** How many documents were read whole, in part or not at all, and which ones (FR-9). */
export function Readings({ label, heading = 'Documents', documents, open }: Props) {
  const counts = (['full', 'partial', 'unread'] as const).flatMap((reading) => {
    const count = documents.filter((d) => d.reading === reading).length
    return count === 0 ? [] : `${count} ${(count > 1 ? MANY_LABELS : READING_LABELS)[reading]}`
  })
  return (
    <details open={open} className="rounded-lg border border-line">
      <summary className="cursor-pointer rounded-lg px-4 py-3 hover:bg-control">
        <span className="font-semibold">{heading} : </span>
        <span>{counts.join(', ')}</span>
      </summary>
      <ul aria-label={label} className="px-4 pb-2 text-[0.9375rem]">
        {documents.map(({ document_id: id, name, reading }) => (
          <li
            key={id}
            className="flex justify-between gap-4 border-t border-line py-2 leading-snug"
          >
            <span className="min-w-0 wrap-anywhere">{name}</span>{' '}
            <span className={`shrink-0 ${reading === 'full' ? 'text-muted' : 'text-warn'}`}>
              {READING_LABELS[reading]}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}
