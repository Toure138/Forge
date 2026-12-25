import type { AlignType } from 'mdast'
import { useState } from 'react'
import { BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { saveBlob } from '../chat/useCitationViewer'
import { BlockActions } from './BlockActions'
import { ShowAllButton } from './ShowAllButton'
import { directionOf } from './direction'
import { Line } from './inlines'
import type { TableBlock as Table } from './readAnswer'
import { cellText, tableAsCsv, tableAsText } from './tableText'

/** Beyond it, a table is reduced to its first rows (spec 025, « Performance »). */
const ROWS_SHOWN = 50

const CELL = 'min-w-36 px-3 py-2 align-top'

/** Without a wish, a column follows the reading direction of the table. */
const alignment = (align: AlignType | undefined): string => {
  switch (align) {
    case 'left':
      return 'text-left'
    case 'center':
      return 'text-center'
    case 'right':
      return 'text-right'
    default:
      return 'text-start'
  }
}

/**
 * A table of an answer (FR-15, FR-16): it scrolls in its own zone, and is copied or exported whole,
 * even when only its first rows are shown.
 */
export function TableBlock({ table }: { table: Table }) {
  const [expanded, setExpanded] = useState(false)
  const { number, align, header, rows } = table
  const name = `tableau ${number}`
  const long = rows.length > ROWS_SHOWN
  const shown = long && !expanded ? rows.slice(0, ROWS_SHOWN) : rows
  const left = rows.length - shown.length

  /** Every row, each with all its columns. */
  const texts = () => [header, ...rows].map((row) => header.map((_, i) => cellText(row[i] ?? [])))

  return (
    <div className="overflow-hidden rounded-lg border border-line">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
        <p className="text-sm font-semibold">Tableau {number}</p>
        <BlockActions>
          <CopyButton text={() => tableAsText(texts())} subject={`le ${name}`} />
          <button
            type="button"
            onClick={() =>
              saveBlob(
                new Blob([tableAsCsv(texts())], { type: 'text/csv;charset=utf-8' }),
                `tableau-${number}.csv`,
              )
            }
            className={`${BUTTON} relative`}
          >
            <span>
              Exporter <span className="sr-only">le {name}</span> en CSV
            </span>
          </button>
        </BlockActions>
      </div>
      {/* Focusable: a wide table scrolls with the keyboard too. */}
      <div
        role="region"
        aria-label={`Tableau ${number}`}
        tabIndex={0}
        dir={directionOf([header, ...rows].flat(2))}
        className="overflow-x-auto focus-visible:-outline-offset-2"
      >
        <table className="w-full text-[0.9375rem] leading-normal">
          <thead className="border-b border-edge bg-control">
            <tr>
              {header.map((cell, i) =>
                // The corner of a comparison is often empty: it is the header of nothing.
                cell.length === 0 ? (
                  <td key={i} className={CELL} />
                ) : (
                  <th
                    key={i}
                    scope="col"
                    className={`${CELL} font-semibold ${alignment(align[i])}`}
                  >
                    <Line nodes={cell} />
                  </th>
                ),
              )}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, i) => (
              <tr key={i} className="border-b border-line last:border-b-0">
                {header.map((_, j) => (
                  <td key={j} className={`${CELL} ${alignment(align[j])}`}>
                    <Line nodes={row[j] ?? []} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {long && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-3 py-1.5">
          <ShowAllButton
            expanded={expanded}
            onToggle={() => setExpanded(!expanded)}
            lines={rows.length}
            subject={name}
          />
          {left > 0 && (
            <p className="text-sm text-muted">
              Il reste {left} {left > 1 ? 'lignes' : 'ligne'}.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
