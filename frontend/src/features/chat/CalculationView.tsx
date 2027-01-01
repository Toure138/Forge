import { Fragment, useEffect, useState } from 'react'
import {
  ApiError,
  type CalculatedRows,
  type CalculationOrigin,
  type CalculationPlace,
  type CalculationView as View,
  getCalculation,
  getCalculationLeftOut,
  getCalculationRows,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { useArrival } from './useArrival'

type Loaded<T> = { status: 'loading' } | { status: 'ready'; value: T } | { status: 'error'; code: string }

/** What `load` gives, once; `load` must keep its identity while what it asks for is the same. */
function useLoaded<T>(load: () => Promise<T>, key: string): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({ status: 'loading' })
  useEffect(() => {
    let active = true
    load().then(
      (value) => active && setState({ status: 'ready', value }),
      (error: unknown) => {
        const code = error instanceof ApiError ? error.code : 'unknown'
        if (active) setState({ status: 'error', code })
      },
    )
    return () => {
      active = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` names all that `load` uses.
  }, [key])
  return state
}

const COUNT = new Intl.NumberFormat('fr-FR')
const rowsOf = (count: number) => `${COUNT.format(count)} ${count > 1 ? 'lignes' : 'ligne'}`

interface Place {
  orgId: string
  of: CalculationPlace
  n: number
}
const keyOf = ({ of, n }: Place) => `${'missionId' in of ? of.missionId : of.messageId}/${n}`

/** People write FCFA; the unit is not said again when the name of the column says it. */
function titleOf({ name, unit }: CalculatedRows['columns'][number]): string {
  const shown = unit === 'XOF' ? 'FCFA' : unit
  const isSaid = [unit, shown].some((one) => one !== null && name.includes(one))
  return isSaid || shown === null ? name : `${name} (${shown})`
}

/**
 * How a result was calculated (spec 035, FR-10): its rows, each opening those of the files behind
 * it, then the operations, what was set aside and the documents. Calculated again when it opens,
 * with the rights of the moment. Every name and every cell is untrusted: plain text only.
 */
export function CalculationView({ takesFocus, ...place }: Place & { takesFocus: boolean }) {
  const { orgId, of, n } = place
  const zone = useArrival<HTMLDivElement>(takesFocus)
  const state = useLoaded(() => getCalculation(orgId, of, n), keyOf(place))
  return (
    <div
      ref={zone}
      tabIndex={-1}
      role="group"
      aria-label={`Calcul ${n}`}
      className="space-y-4 border-t border-line px-4 py-3 text-[0.9375rem] outline-none"
    >
      {state.status === 'loading' && <p role="status">Calcul en cours…</p>}
      {state.status === 'error' && (
        <p role="alert" className="text-danger">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && <Details view={state.value} place={place} />}
    </div>
  )
}

function Details({ view, place }: { view: View; place: Place }) {
  const { documents, rows_read, steps, aside, aside_total, left_out, result, rounding } = view
  const [showsLeftOut, setShowsLeftOut] = useState(false)
  return (
    <>
      <Rows label={`Résultat du calcul ${view.n}`} rows={result} origin={place} />
      <div>
        <p className="font-semibold">Opérations</p>
        <ol className="list-decimal space-y-1 pl-5">
          <li>
            {rowsOf(rows_read)} {rows_read > 1 ? 'lues' : 'lue'} dans{' '}
            <span className="wrap-anywhere">{documents.map(({ name }) => name).join(', ')}</span>
          </li>
          {steps.map(({ sentence, rows, notes }, index) => (
            <li key={index} className="wrap-anywhere">
              {sentence} <span className="text-muted">→ {rowsOf(rows)}</span>
              {notes.map((note) => (
                <span key={note} className="block text-sm text-muted">
                  {note}
                </span>
              ))}
            </li>
          ))}
        </ol>
        {left_out > 0 && (
          <button
            type="button"
            aria-expanded={showsLeftOut}
            onClick={() => setShowsLeftOut(!showsLeftOut)}
            className="min-h-11 cursor-pointer rounded-lg px-1 font-semibold underline hover:bg-control"
          >
            {rowsOf(left_out)} non {left_out > 1 ? 'comptées' : 'comptée'}
          </button>
        )}
        {showsLeftOut && <Origin {...place} row={null} />}
        {rounding !== null && <p className="mt-1 text-sm text-muted">{rounding}</p>}
      </div>
      {aside_total > 0 && (
        <details>
          <summary className="w-fit cursor-pointer py-1 font-semibold text-warn">
            {rowsOf(aside_total)} {aside_total > 1 ? 'écartées' : 'écartée'}
          </summary>
          <ul className="space-y-1 pt-1">
            {aside.map((one, index) => (
              <li key={index} className="wrap-anywhere">
                {one.table}, ligne {one.line}
                {one.column !== null && `, ${one.column}`}
                {one.written !== '' && ` : « ${one.written} »`}{' '}
                <span className="text-muted">{one.reason}</span>
              </li>
            ))}
            {aside_total > aside.length && <li>et {rowsOf(aside_total - aside.length)} de plus</li>}
          </ul>
        </details>
      )}
    </>
  )
}

const CELL = 'border-b border-line px-3 py-2 text-left align-top'

/** `origin`: each row then opens those of the files behind it, one at a time. */
function Rows({ label, rows: shown, origin }: {
  label: string
  rows: CalculatedRows
  origin?: Place
}) {
  const { columns, rows, total, lines } = shown
  const [opened, setOpened] = useState<number | null>(null)
  const numbered = lines.length === rows.length && lines.length > 0
  const width = columns.length + (origin !== undefined || numbered ? 1 : 0)
  return (
    <div>
      <div
        role="region"
        aria-label={label}
        tabIndex={0}
        className="overflow-x-auto rounded-lg border border-line focus-visible:-outline-offset-2"
      >
        <table className="w-full leading-normal">
          <thead className="bg-control">
            <tr>
              {numbered && (
                <th scope="col" className={`${CELL} font-semibold`}>
                  Ligne
                </th>
              )}
              {columns.map((column, index) => (
                <th key={index} scope="col" className={`${CELL} font-semibold`}>
                  {titleOf(column)}
                </th>
              ))}
              {origin !== undefined && (
                <th scope="col" className={`${CELL} font-semibold`}>
                  Détail
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((cells, row) => {
              const isOpen = opened === row
              return (
                <Fragment key={row}>
                  <tr>
                    {numbered && <td className={`${CELL} text-muted tabular-nums`}>{lines[row]}</td>}
                    {cells.map((cell, index) => (
                      <td key={index} className={`${CELL} tabular-nums`}>
                        {cell}
                      </td>
                    ))}
                    {origin !== undefined && (
                      <td className="border-b border-line px-1 py-0 align-top">
                        <button
                          type="button"
                          aria-expanded={isOpen}
                          aria-label={`Lignes d'origine de ${cells[0] || `la ligne ${row + 1}`}`}
                          onClick={() => setOpened(isOpen ? null : row)}
                          className="min-h-11 cursor-pointer rounded-lg px-2 underline hover:bg-control"
                        >
                          Lignes
                        </button>
                      </td>
                    )}
                  </tr>
                  {isOpen && origin !== undefined && (
                    <tr>
                      <td colSpan={width} className="border-b border-line p-3">
                        <Origin {...origin} row={row} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
      {total > rows.length && (
        <p className="mt-1 text-sm text-muted">
          {rowsOf(rows.length)} sur {COUNT.format(total)}
        </p>
      )}
    </div>
  )
}

/** The rows behind `row` or, without it, those behind none. */
function Origin({ row, ...place }: Place & { row: number | null }) {
  const { orgId, of, n } = place
  const state = useLoaded<CalculationOrigin>(
    () =>
      row === null
        ? getCalculationLeftOut(orgId, of, n)
        : getCalculationRows(orgId, of, n, row),
    `${keyOf(place)}/${row}`,
  )
  if (state.status === 'loading') return <p role="status">Lecture des lignes…</p>
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code)}
      </p>
    )
  }
  return (
    <div className="space-y-3">
      {state.value.tables.map(({ table, rows }) => (
        <div key={table} className="space-y-1">
          <p className="wrap-anywhere text-muted">{table}</p>
          <Rows label={`Lignes de ${table}`} rows={rows} />
        </div>
      ))}
    </div>
  )
}
