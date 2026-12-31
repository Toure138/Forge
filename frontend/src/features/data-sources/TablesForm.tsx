import { type FormEvent, useEffect, useRef, useState } from 'react'
import {
  type DataSourceAdmin,
  type FoundDataTable,
  type OpenedDataTable,
  findDataTables,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { BADGE, BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'
import { type Asked, Shown } from '../applications/PickDialog'
import { COLUMN_KIND_LABELS } from './sourceWords'

const MAX_TABLES = 50
const MAX_COLUMNS = 40

interface Props {
  orgId: string
  source: DataSourceAdmin
  onCancel: () => void
  /** Throws what the server refuses. */
  onSave: (tables: OpenedDataTable[]) => Promise<void>
}

const keyOf = ({ schema_name, name }: { schema_name: string; name: string }) =>
  JSON.stringify([schema_name, name])

/** What the role of the connection may read, and what is opened of it (FR-6): names of the
 * database, untrusted, React text only. Nothing is opened by itself. */
export function TablesForm({ orgId, source, onCancel, onSave }: Props) {
  const [asked, setAsked] = useState<Asked<{ tables: FoundDataTable[]; more: boolean }>>({ status: 'asking' })
  const [asks, setAsks] = useState(0)
  const [opened, setOpened] = useState<Readonly<Record<string, OpenedDataTable>>>(() =>
    Object.fromEntries(
      source.tables.map(({ schema_name, name, label, columns }) => [
        keyOf({ schema_name, name }),
        { schema_name, name, label, columns: columns.map((one) => one.name) },
      ]),
    ),
  )
  const [query, setQuery] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const isThere = useRef(true)
  const box = useRef<HTMLFormElement>(null)
  useEffect(() => {
    isThere.current = true
    box.current?.focus()
    return () => {
      isThere.current = false
    }
  }, [])
  useEffect(() => {
    let isCurrent = true
    findDataTables(orgId, source.id).then(
      (found) => isCurrent && setAsked({ status: 'found', found }),
      (err: unknown) => isCurrent && setAsked({ status: 'refused', message: errorMessage(err) }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, source.id, asks])

  const put = (key: string, table: OpenedDataTable | null) =>
    setOpened(({ [key]: _gone, ...others }) => (table === null ? others : { ...others, [key]: table }))
  const count = Object.keys(opened).length

  const save = async (e: FormEvent) => {
    e.preventDefault()
    if (isSaving || asked.status !== 'found') return
    setIsSaving(true)
    setError(null)
    // A table or a column that is gone from the database is no longer opened.
    const tables = asked.found.tables.flatMap((table) => {
      const mine = opened[keyOf(table)]
      if (mine === undefined) return []
      const columns = table.columns.map(({ name }) => name).filter((name) => mine.columns.includes(name))
      return [{ ...mine, label: mine.label.trim(), columns }]
    })
    try {
      if (tables.some(({ columns }) => columns.length === 0)) {
        setError('Choisissez au moins une colonne pour chaque table ouverte.')
      } else await onSave(tables)
    } catch (err) {
      if (isThere.current) setError(errorMessage(err))
    }
    if (isThere.current) setIsSaving(false)
  }

  return (
    <form
      ref={box}
      tabIndex={-1}
      aria-label={`Tables de ${source.name}`}
      onSubmit={(e) => void save(e)}
      className="space-y-3 border-t border-line pt-4 outline-none"
    >
      <Shown
        asked={asked}
        waiting="Lecture des tables…"
        onRetry={() => {
          setAsked({ status: 'asking' })
          setAsks((n) => n + 1)
        }}
      >
        {({ tables, more }) => (
          <>
            {tables.length === 0 && (
              <p className="text-warn">Ce compte ne peut lire aucune table.</p>
            )}
            {tables.length > 8 && (
              <input
                type="search"
                aria-label="Chercher une table"
                placeholder="Chercher une table"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className={`${FIELD} max-w-md`}
              />
            )}
            <ul aria-label="Tables" className="divide-y divide-line">
              {tables
                .filter(({ name }) => name.toLowerCase().includes(query.trim().toLowerCase()))
                .map((table) => {
                  const key = keyOf(table)
                  return (
                    <Row
                      key={key}
                      table={table}
                      opened={opened[key]}
                      mayOpen={count < MAX_TABLES}
                      onChange={(next) => put(key, next)}
                    />
                  )
                })}
            </ul>
            {more && <p className="text-sm text-warn">D'autres tables ne sont pas montrées.</p>}
          </>
        )}
      </Shown>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {asked.status === 'found' && (
          <button type="submit" aria-disabled={isSaving} className={`${MAIN_BUTTON} aria-disabled:opacity-60`}>
            Enregistrer
          </button>
        )}
        <button type="button" onClick={onCancel} className={BUTTON}>
          Annuler
        </button>
        <p role="status" className="text-sm text-muted">
          {isSaving && 'Enregistrement…'}
        </p>
      </div>
    </form>
  )
}

function Row({
  table: { schema_name, name, view, filtered, columns },
  opened,
  mayOpen,
  onChange,
}: {
  table: FoundDataTable
  opened: OpenedDataTable | undefined
  mayOpen: boolean
  onChange: (next: OpenedDataTable | null) => void
}) {
  const isOpen = opened !== undefined
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <label className="flex min-h-11 min-w-0 cursor-pointer items-center gap-2.5 wide:pointer-fine:min-h-9">
          <input
            type="checkbox"
            checked={isOpen}
            disabled={!isOpen && !mayOpen}
            onChange={(e) =>
              onChange(
                e.target.checked
                  ? {
                      schema_name,
                      name,
                      label: name.slice(0, 80),
                      columns: columns.slice(0, MAX_COLUMNS).map((one) => one.name),
                    }
                  : null,
              )
            }
            className="size-4 shrink-0"
          />
          <span className="min-w-0 font-medium wrap-anywhere">
            {name}
            {schema_name !== 'public' && <span className="text-sm text-muted">{` (${schema_name})`}</span>}
          </span>
        </label>
        {view && <p className={BADGE}>Vue</p>}
        {/* FR-6: who sees which rows is decided there, not here. */}
        <p className={`${BADGE} ${filtered ? 'text-ok' : 'text-muted'}`}>
          {filtered ? 'Lignes selon la personne' : 'Toutes les lignes'}
        </p>
      </div>
      {isOpen && (
        <div className="mt-1 space-y-2 pb-2 pl-6.5">
          <label className="block max-w-md text-sm">
            Nom affiché
            <span className="sr-only">{`, ${name}`}</span>
            <input
              type="text"
              required
              autoComplete="off"
              maxLength={80}
              value={opened.label}
              onChange={(e) => onChange({ ...opened, label: e.target.value })}
              className={`${FIELD} mt-1`}
            />
          </label>
          <details>
            <summary className="w-fit cursor-pointer py-1 text-sm underline pointer-coarse:py-3">
              {`Colonnes (${opened.columns.length} sur ${columns.length})`}
              <span className="sr-only"> : {name}</span>
            </summary>
            <div className="grid gap-x-4 split:grid-cols-2">
              {columns.map((column) => {
                const isIn = opened.columns.includes(column.name)
                return (
                  <label
                    key={column.name}
                    className="flex min-h-11 cursor-pointer items-center gap-2 text-sm wide:pointer-fine:min-h-8"
                  >
                    <input
                      type="checkbox"
                      checked={isIn}
                      disabled={!isIn && opened.columns.length >= MAX_COLUMNS}
                      onChange={() =>
                        onChange({
                          ...opened,
                          columns: isIn
                            ? opened.columns.filter((one) => one !== column.name)
                            : [...opened.columns, column.name],
                        })
                      }
                      className="size-4 shrink-0"
                    />
                    <span className="min-w-0 wrap-anywhere">
                      {column.name} <span className="text-muted">{COLUMN_KIND_LABELS[column.kind]}</span>
                    </span>
                  </label>
                )
              })}
            </div>
          </details>
        </div>
      )}
    </li>
  )
}
