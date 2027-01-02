import type { AlignType } from 'mdast'
import { type ReactNode, Suspense, lazy, use, useLayoutEffect, useMemo, useState } from 'react'
import { BUTTON } from '../agents/styles'
import { CopyButton } from '../chat/CopyButton'
import { saveBlob } from '../chat/useCitationViewer'
import { Icon } from '../layout/Icon'
import { AnswerBlocks, ChartAsked } from './answerBlocks'
import { BlockActions } from './BlockActions'
import { BlockBoundary } from './BlockBoundary'
import { QuotedNames } from './QuotedNames'
import { ShowAllButton } from './ShowAllButton'
import { type ChartKind, chartOf, chartsOf } from './chartOf'
import { directionOf } from './direction'
import { InProgress } from './inProgress'
import { Line } from './inlines'
import type { TableBlock as Table } from './readAnswer'
import { type SortDirection, sortedRows } from './tableSort'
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

interface Sort {
  column: number
  direction: SortDirection
}

const KINDS: readonly { kind: ChartKind; label: string }[] = [
  { kind: 'graph', label: 'Voir en graphique' },
  { kind: 'indicators', label: 'Voir en indicateurs' },
]

/** The drawings, loaded when a table is first seen otherwise: most answers have none. */
const chartOnDemand = () =>
  lazy(() => import('./charts/Chart').then(({ Chart }) => ({ default: Chart })))

/** Ascending, descending, then the order of the answer again. */
function nextSort(sort: Sort | null, column: number): Sort | null {
  if (sort?.column !== column) return { column, direction: 'ascending' }
  return sort.direction === 'ascending' ? { column, direction: 'descending' } : null
}

/**
 * A table of an answer (FR-15, FR-16): it scrolls in its own zone, and is copied or exported whole,
 * even when only its first rows are shown. Once finished, it is sorted by any column (spec 026), and
 * its numbers are drawn in its place if the server has found them in their sources (spec 027).
 */
export function TableBlock({ table }: { table: Table }) {
  const [expanded, setExpanded] = useState(false)
  const [sort, setSort] = useState<Sort | null>(null)
  /** What the person chose; until then the table (D2), or the chart that the question asked for. */
  const [chosen, setView] = useState<ChartKind | 'table'>()
  const [hasFailed, setHasFailed] = useState(false)
  const [Chart, setChart] = useState(chartOnDemand)
  const inProgress = use(InProgress)
  const given = use(AnswerBlocks).find(({ line }) => line === table.line)
  const read = useMemo(() => (given === undefined ? undefined : chartOf(table, given)), [table, given])
  const drawing = read?.state === 'read' ? read.drawing : undefined
  const isAsked = use(ChartAsked) && chartsOf(drawing?.charts ?? [], 'graph').length > 0
  const view = chosen ?? (isAsked ? 'graph' : 'table')
  const { number, align, header, rows } = table
  const name = `tableau ${number}`
  const long = rows.length > ROWS_SHOWN
  /** The places in `rows`, all of them: what is left out is chosen after the sort. */
  const order = useMemo(
    () => (sort === null ? rows.map((_, i) => i) : sortedRows(rows, sort.column, sort.direction)),
    [rows, sort],
  )
  const shown = long && !expanded ? order.slice(0, ROWS_SHOWN) : order
  const left = rows.length - shown.length
  const columnName = (i: number) => cellText(header[i]) || `la colonne ${i + 1}`

  /** Every row in the order shown, each with all its columns. */
  const texts = () => [header, ...order.map((i) => rows[i])].map((row) => header.map((_, i) => cellText(row[i] ?? [])))

  return (
    <div className="overflow-hidden rounded-lg border border-line">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-line px-3 py-1.5">
        <div className="flex flex-wrap items-baseline gap-x-3 text-sm">
          <p className="font-semibold">Tableau {number}</p>
          <p role="status" className="text-muted">
            {sort !== null &&
              `Trié par ${columnName(sort.column)}, ordre ${sort.direction === 'ascending' ? 'croissant' : 'décroissant'}`}
          </p>
        </div>
        <BlockActions>
          {/* The same button goes back to the table: the focus stays on it. */}
          {KINDS.filter(({ kind }) => chartsOf(drawing?.charts ?? [], kind).length > 0).map(
            ({ kind, label }) => (
              <button
                key={kind}
                type="button"
                onClick={() => {
                  setHasFailed(false)
                  setView(view === kind ? 'table' : kind)
                }}
                className={`${BUTTON} relative`}
              >
                <span>
                  {view === kind ? 'Voir le tableau ' : label}
                  <span className="sr-only">{view === kind ? number : `, ${name}`}</span>
                </span>
              </button>
            ),
          )}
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
      {drawing !== undefined && view !== 'table' ? (
        <BlockBoundary
          source={view}
          fallback={
            <Failed
              onFailed={() => {
                setView('table')
                setHasFailed(true)
                // It would keep its failure for ever: the next one tries to load again.
                setChart(chartOnDemand())
              }}
            />
          }
        >
          <Suspense fallback={<p className="px-3 py-4 text-muted">Chargement…</p>}>
            <Chart key={view} drawing={drawing} kind={view} order={order} />
          </Suspense>
        </BlockBoundary>
      ) : (
        <>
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
                  {header.map((cell, i) => {
                    const direction = sort?.column === i ? sort.direction : undefined
                    return (
                      <th
                        key={i}
                        scope="col"
                        aria-sort={inProgress ? undefined : (direction ?? 'none')}
                        className={`${CELL} font-semibold ${alignment(align[i])}`}
                      >
                        <span className="inline-flex items-center gap-1">
                          <span>
                            <Line nodes={cell} />
                          </span>
                          {/* Beside the words, which may hold a source or a link. Its place is kept
                              until the answer is finished. */}
                          {inProgress ? (
                            <span className="-my-2 size-11 shrink-0" />
                          ) : (
                            <button
                              type="button"
                              aria-label={`Trier par ${columnName(i)}`}
                              onClick={() => setSort(nextSort(sort, i))}
                              className={`-my-2 grid size-11 shrink-0 cursor-pointer place-items-center rounded-lg hover:bg-control-hover focus-visible:-outline-offset-2 ${direction === undefined ? 'text-muted' : 'text-ink'}`}
                            >
                              <Icon
                                name={direction === undefined ? 'select' : 'down'}
                                className={`size-4 ${direction === 'ascending' ? 'rotate-180' : ''}`}
                              />
                            </button>
                          )}
                        </span>
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i} className="border-b border-line last:border-b-0">
                    {header.map((_, j) => (
                      <td key={j} className={`${CELL} ${alignment(align[j])}`}>
                        <Line nodes={rows[i][j] ?? []} />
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
        </>
      )}
      {read?.state === 'read' && read.notFound.length > 0 && (
        <Said>
          Graphique non proposé pour <QuotedNames names={read.notFound} /> : un chiffre n'a pas été
          retrouvé dans sa source.
        </Said>
      )}
      {read?.state === 'read' && read.tooLarge && (
        <Said>Trop de valeurs pour un graphique lisible.</Said>
      )}
      {(read?.state === 'invalid' || hasFailed) && (
        <Said role={hasFailed ? 'alert' : undefined}>Cet affichage n'est pas disponible.</Said>
      )}
    </div>
  )
}

/** Why something is not drawn: one of the sentences of FR-7 and FR-21, never a cause. */
function Said({ role, children }: { role?: 'alert'; children: ReactNode }) {
  return (
    <p role={role} className="border-t border-line px-3 py-2 text-sm wrap-anywhere text-muted">
      {children}
    </p>
  )
}

/** In place of a drawing that failed, until the table is back. */
function Failed({ onFailed }: { onFailed: () => void }) {
  useLayoutEffect(onFailed)
  return null
}
