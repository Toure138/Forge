import { type KeyboardEvent, useCallback, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { BUTTON, MAIN_BUTTON, QUIET_DANGER, SMALL_BUTTON, SMALL_FIELD } from '../agents/styles'
import { type CheckedTable, doubts, withCell, withRow } from './photoTable'

interface Props {
  photo: File
  table: CheckedTable
  onChange: (table: CheckedTable) => void
  onClose: () => void
  /** Only once nothing is in doubt. */
  onUse: () => void
}

const STOPS = 'button:not(:disabled), input, [tabindex="0"]'

/**
 * The photo beside its table (spec 048, FR-11): each doubtful cell is written again or confirmed
 * before the table can be used. On a phone, one card for each line. Its texts are untrusted.
 */
export function PhotoTableDialog({ photo, table, onChange, onClose, onUse }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const left = doubts(table)

  useEffect(() => box.current?.focus(), [])
  /** Its address lives as long as the image. */
  const showPhoto = useCallback(
    (image: HTMLImageElement) => {
      const url = URL.createObjectURL(photo)
      image.src = url
      return () => URL.revokeObjectURL(url)
    },
    [photo],
  )

  /** The next cell to look at, or « Utiliser ce tableau ». */
  const goOn = () =>
    requestAnimationFrame(() => {
      const next = box.current?.querySelector<HTMLElement>('[data-doubtful] input, [data-use]')
      next?.focus()
    })

  const onKeyDown = (e: KeyboardEvent) => {
    // The screen behind has its own keys.
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    const stops = [...(box.current?.querySelectorAll<HTMLElement>(STOPS) ?? [])]
    const at = stops.findIndex((stop) => stop === document.activeElement)
    const isLast = e.shiftKey ? at <= 0 : at === stops.length - 1
    if (!isLast) return
    e.preventDefault()
    stops.at(e.shiftKey ? -1 : 0)?.focus()
  }

  return createPortal(
    <div
      className="fixed inset-0 z-40 grid place-items-center bg-black/55 split:p-6"
      onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal
        aria-label="Vérifier le tableau"
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="flex h-full max-h-full w-full min-w-0 flex-col overflow-hidden bg-page text-base leading-normal text-ink outline-none split:h-auto split:max-w-6xl split:rounded-lg split:border split:border-line"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-3 py-2">
          <h2 className="font-semibold">Vérifier le tableau</h2>
          <button type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden split:flex-row">
          <div
            role="region"
            aria-label="Photo"
            tabIndex={0}
            className="max-h-[30dvh] shrink-0 overflow-auto border-b border-line -outline-offset-2 split:max-h-none split:w-2/5 split:border-r split:border-b-0"
          >
            <img ref={showPhoto} alt="" className="w-full" />
          </div>
          <div className="min-h-0 min-w-0 flex-1 space-y-3 overflow-auto p-3">
            {table.incomplete && (
              <p className="text-sm text-warn">
                Une partie de la photo n'a pas été lue : le tableau est trop grand.
              </p>
            )}
            <table className="w-full border-separate border-spacing-1 max-split:block">
              <thead className="max-split:block">
                <tr className="max-split:grid max-split:gap-1 max-split:pb-3">
                  {table.columns.map((title, column) => (
                    <th key={column} scope="col" className="min-w-28 p-0 text-left">
                      <input
                        aria-label={`Titre de la colonne ${column + 1}`}
                        value={title}
                        onChange={(e) =>
                          onChange({
                            ...table,
                            columns: table.columns.map((old, n) => (n === column ? e.target.value : old)),
                          })
                        }
                        className={`${SMALL_FIELD} w-full font-semibold`}
                      />
                    </th>
                  ))}
                  <th className="p-0 max-split:hidden">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody className="max-split:block max-split:space-y-3">
                {table.rows.map((row, line) => (
                  <tr
                    key={row.key}
                    className="max-split:grid max-split:gap-1 max-split:rounded-lg max-split:border max-split:border-line max-split:p-2"
                  >
                    {row.cells.map(({ text, doubtful }, column) => {
                      const name = `${table.columns[column]}, ligne ${line + 1}`
                      return (
                        <td key={column} data-doubtful={doubtful || undefined} className="p-0 align-top">
                          <div className="flex items-center gap-1">
                            <span aria-hidden className="w-24 shrink-0 truncate text-sm text-muted split:hidden">
                              {table.columns[column]}
                            </span>
                            <input
                              aria-label={doubtful ? `${name}, à vérifier` : name}
                              value={text}
                              onChange={(e) => onChange(withCell(table, row.key, column, e.target.value))}
                              className={`${SMALL_FIELD} w-full flex-1 ${doubtful ? 'border-2 border-warn text-warn' : ''}`}
                            />
                            {doubtful && (
                              <button
                                type="button"
                                aria-label={`Confirmer : ${name}`}
                                onClick={() => {
                                  onChange(withCell(table, row.key, column, text))
                                  goOn()
                                }}
                                className={SMALL_BUTTON}
                              >
                                OK
                              </button>
                            )}
                          </div>
                        </td>
                      )
                    })}
                    <td className="p-0 align-top">
                      <button
                        type="button"
                        aria-label={`Retirer la ligne ${line + 1}`}
                        onClick={() => {
                          onChange({ ...table, rows: table.rows.filter(({ key }) => key !== row.key) })
                          goOn()
                        }}
                        className={QUIET_DANGER}
                      >
                        Retirer
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button type="button" onClick={() => onChange(withRow(table))} className={SMALL_BUTTON}>
              Ajouter une ligne
            </button>
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-3 border-t border-line px-3 py-2">
          <p role="status" className="text-sm text-warn">
            {left > 0 && `${left} ${left > 1 ? 'cases' : 'case'} à vérifier`}
          </p>
          <button
            type="button"
            data-use
            disabled={left > 0 || table.rows.length === 0}
            onClick={onUse}
            className={MAIN_BUTTON}
          >
            Utiliser ce tableau
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}
