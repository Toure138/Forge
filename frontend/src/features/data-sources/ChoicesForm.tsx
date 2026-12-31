import { useId, useRef, useState } from 'react'
import type { DataColumn, DataEach, DataMeasureKind, DataPreview, DataTest } from '../../lib/api'
import { FIELD, SMALL_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import {
  type Choices,
  type FilterLine,
  EACH_WORDS,
  KIND_TESTS,
  MAX_FILTERS,
  MAX_MEASURES,
  MEASURE_WORDS,
  PERIODS,
  type Period,
  TEST_WORDS,
  filterOn,
  periodFilters,
} from './requests'

const CHIP = `${SMALL_BUTTON} aria-pressed:bg-ink aria-pressed:text-page`
const SELECT = `${FIELD} min-h-11`
const LEGEND = 'mb-2 font-semibold'
const EACH = Object.keys(EACH_WORDS) as DataEach[]
const PERIOD_KEYS = Object.keys(PERIODS) as Period[]

interface Props {
  columns: readonly DataColumn[]
  /** Rows of the table already shown, to choose a value from. */
  sample: DataPreview | null
  choices: Choices
  onChange: (next: Choices) => void
}

/** Names from the opened table, tests from a closed list, values as they are typed (FR-9, FR-10). */
export function ChoicesForm({ columns, sample, choices, onChange }: Props) {
  const addButton = useRef<HTMLButtonElement>(null)
  /** The line just added takes the focus. */
  const [added, setAdded] = useState(0)
  const set = (changed: Partial<Choices>) => onChange({ ...choices, ...changed })
  const { filters, measures, dateColumn, period, isSummary } = choices
  const dates = columns.filter(({ kind }) => kind === 'date')
  const mayFilter = filters.length + periodFilters(choices) < MAX_FILTERS

  const addFilter = () => {
    setAdded(added + 1)
    set({ filters: [...filters, { key: added + 1, ...filterOn(columns[0]) }] })
  }
  const removeFilter = (gone: number) => {
    set({ filters: filters.filter(({ key }) => key !== gone) })
    requestAnimationFrame(() => addButton.current?.focus())
  }

  return (
    <div className="space-y-4">
      {dateColumn !== null && (
        <fieldset>
          <legend className={LEGEND}>Période</legend>
          <div className="flex flex-wrap gap-2">
            {PERIOD_KEYS.map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={period === key}
                // A period takes up to two of the five filters.
                disabled={key !== 'all' && filters.length > MAX_FILTERS - 2}
                onClick={() => set({ period: key })}
                className={CHIP}
              >
                {PERIODS[key]}
              </button>
            ))}
          </div>
          {period !== 'all' && (dates.length > 1 || period === 'dates') && (
            <div className="mt-2 grid gap-2 split:grid-cols-3">
              {dates.length > 1 && (
                <Choice
                  label="Date"
                  value={dateColumn}
                  options={dates.map(({ name }) => [name, name])}
                  onChange={(value) => set({ dateColumn: value })}
                />
              )}
              {period === 'dates' && (
                <>
                  <Day label="Du" value={choices.from} onChange={(from) => set({ from })} />
                  <Day label="Au" value={choices.to} onChange={(to) => set({ to })} />
                </>
              )}
            </div>
          )}
        </fieldset>
      )}
      <fieldset>
        <legend className={LEGEND}>Filtres</legend>
        <ul className="space-y-3 empty:hidden">
          {filters.map((line, at) => (
            <li key={line.key}>
              <Filter
                line={line}
                n={at + 1}
                isNew={line.key === added}
                columns={columns}
                values={valuesOf(sample, line.column)}
                onChange={(next) =>
                  set({ filters: filters.map((one) => (one.key === line.key ? next : one)) })
                }
                onRemove={() => removeFilter(line.key)}
              />
            </li>
          ))}
        </ul>
        <button
          ref={addButton}
          type="button"
          disabled={!mayFilter}
          onClick={addFilter}
          className={`${SMALL_BUTTON} ${filters.length > 0 ? 'mt-3' : ''}`}
        >
          <Icon name="add" />
          Ajouter un filtre
        </button>
      </fieldset>
      <fieldset>
        <legend className={LEGEND}>Résultat</legend>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={!isSummary}
            onClick={() => set({ isSummary: false })}
            className={CHIP}
          >
            Toutes les lignes
          </button>
          <button
            type="button"
            aria-pressed={isSummary}
            onClick={() => set({ isSummary: true })}
            className={CHIP}
          >
            Résumé
          </button>
        </div>
        {isSummary && (
          <div className="mt-3 space-y-3">
            <div className="grid gap-2 split:grid-cols-2">
              <Choice
                label="Par"
                value={choices.by}
                options={[['', 'Aucun regroupement'], ...columns.map(({ name }) => [name, name] as const)]}
                onChange={(by) => set({ by, each: 'value' })}
              />
              {dates.some(({ name }) => name === choices.by) && (
                <Choice
                  label="Chaque"
                  value={choices.each}
                  options={EACH.map((key) => [key, EACH_WORDS[key]])}
                  onChange={(each) => set({ each: each as DataEach })}
                />
              )}
            </div>
            <Measures columns={columns} measures={measures} onChange={(next) => set({ measures: next })} />
          </div>
        )}
      </fieldset>
    </div>
  )
}

function valuesOf(sample: DataPreview | null, column: string): string[] {
  const at = sample?.columns.indexOf(column) ?? -1
  if (sample === null || at === -1) return []
  return [...new Set(sample.rows.map((row) => row[at]))].filter((one) => one !== '' && one.length <= 100)
}

function Measures({
  columns,
  measures,
  onChange,
}: {
  columns: readonly DataColumn[]
  measures: Choices['measures']
  onChange: (next: Choices['measures']) => void
}) {
  const addButton = useRef<HTMLButtonElement>(null)
  const [added, setAdded] = useState<number | null>(null)
  const numbers = columns.filter(({ kind }) => kind === 'number')
  if (numbers.length === 0) return null
  const taken = new Set(measures.map(({ does, column }) => `${does} ${column}`))
  // The first calculation that is not there yet: the same one twice is refused.
  const next = numbers
    .flatMap(({ name }) => (Object.keys(MEASURE_WORDS) as DataMeasureKind[]).map((does) => ({ does, column: name })))
    .find(({ does, column }) => !taken.has(`${does} ${column}`))
  return (
    <>
      <ul className="space-y-3 empty:hidden">
        {measures.map((line, at) => {
          const others = new Set(
            measures.filter(({ key }) => key !== line.key).map(({ does, column }) => `${does} ${column}`),
          )
          const put = (changed: Partial<typeof line>) =>
            onChange(measures.map((one) => (one.key === line.key ? { ...one, ...changed } : one)))
          return (
            <li key={line.key} className="flex items-end gap-2">
              <div className="grid min-w-0 flex-1 grid-cols-2 gap-2">
                <Choice
                  label="Calcul"
                  autoFocus={line.key === added}
                  of={`calcul ${at + 1}`}
                  value={line.does}
                  options={Object.entries(MEASURE_WORDS).filter(
                    ([does]) => !others.has(`${does} ${line.column}`),
                  )}
                  onChange={(does) => put({ does: does as DataMeasureKind })}
                />
                <Choice
                  label="De"
                  of={`calcul ${at + 1}`}
                  value={line.column}
                  options={numbers
                    .filter(({ name }) => !others.has(`${line.does} ${name}`))
                    .map(({ name }) => [name, name])}
                  onChange={(column) => put({ column })}
                />
              </div>
              <Remove
                what={`le calcul ${at + 1}`}
                onRemove={() => {
                  onChange(measures.filter(({ key }) => key !== line.key))
                  requestAnimationFrame(() => addButton.current?.focus())
                }}
              />
            </li>
          )
        })}
      </ul>
      {next !== undefined && measures.length < MAX_MEASURES && (
        <button
          ref={addButton}
          type="button"
          onClick={() => {
            const key = Math.max(-1, ...measures.map((one) => one.key)) + 1
            setAdded(key)
            onChange([...measures, { key, ...next }])
          }}
          className={SMALL_BUTTON}
        >
          <Icon name="add" />
          Ajouter un calcul
        </button>
      )}
    </>
  )
}

function Filter({
  line,
  n,
  isNew,
  columns,
  values,
  onChange,
  onRemove,
}: {
  line: FilterLine
  n: number
  isNew: boolean
  columns: readonly DataColumn[]
  values: readonly string[]
  onChange: (next: FilterLine) => void
  onRemove: () => void
}) {
  const kind = columns.find(({ name }) => name === line.column)?.kind ?? 'text'
  const of = `filtre ${n}`
  const listId = useId()
  const put = (value: string) => onChange({ ...line, value })
  return (
    <div className="flex items-end gap-2">
      <div className="grid min-w-0 flex-1 gap-2 split:grid-cols-3">
        <Choice
          label="Colonne"
          of={of}
          autoFocus={isNew}
          value={line.column}
          options={columns.map(({ name }) => [name, name])}
          onChange={(column) => {
            const next = columns.find(({ name }) => name === column)
            if (next !== undefined) onChange({ key: line.key, ...filterOn(next) })
          }}
        />
        <Choice
          label="Condition"
          of={of}
          value={line.test}
          options={KIND_TESTS[kind].map((test) => [test, TEST_WORDS[test]])}
          onChange={(test) => onChange({ ...line, test: test as DataTest })}
        />
        {line.test !== 'empty' &&
          (kind === 'date' ? (
            <Day label="Valeur" of={of} required value={line.value} onChange={put} />
          ) : kind === 'boolean' ? (
            <Choice
              label="Valeur"
              of={of}
              value={line.value}
              options={[['oui', 'Oui'], ['non', 'Non']]}
              onChange={put}
            />
          ) : (
            <label className="text-sm">
              Valeur
              <span className="sr-only">{`, ${of}`}</span>
              <input
                type="text"
                list={kind === 'text' && values.length > 0 ? listId : undefined}
                required
                autoComplete="off"
                maxLength={100}
                inputMode={kind === 'number' ? 'decimal' : undefined}
                pattern={kind === 'number' ? '\\s*[\\-+]?[0-9 \\u00a0\\u202f]*[.,]?[0-9]+\\s*' : undefined}
                title={kind === 'number' ? 'Un nombre' : undefined}
                value={line.value}
                onChange={(e) => put(e.target.value)}
                className={`${SELECT} mt-1`}
              />
              {kind === 'text' && (
                <datalist id={listId}>
                  {values.map((one) => (
                    <option key={one} value={one} />
                  ))}
                </datalist>
              )}
            </label>
          ))}
      </div>
      <Remove what={`le filtre ${n}`} onRemove={onRemove} />
    </div>
  )
}

function Remove({ what, onRemove }: { what: string; onRemove: () => void }) {
  return (
    <button
      type="button"
      aria-label={`Retirer ${what}`}
      onClick={onRemove}
      className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full text-muted hover:bg-control hover:text-ink"
    >
      <Icon name="close" />
    </button>
  )
}

function Choice({
  label,
  of,
  value,
  options,
  autoFocus,
  onChange,
}: {
  label: string
  /** Which line, for a screen reader. */
  of?: string
  value: string
  options: readonly (readonly [value: string, text: string])[]
  autoFocus?: boolean
  onChange: (value: string) => void
}) {
  const id = useId()
  return (
    <div className="min-w-0 text-sm">
      <label htmlFor={id}>
        {label}
        {of !== undefined && <span className="sr-only">{`, ${of}`}</span>}
      </label>
      <select
        id={id}
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${SELECT} mt-1`}
      >
        {options.map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </div>
  )
}

function Day({
  label,
  of,
  value,
  required = false,
  onChange,
}: {
  label: string
  of?: string
  value: string
  required?: boolean
  onChange: (value: string) => void
}) {
  return (
    <label className="min-w-0 text-sm">
      {label}
      {of !== undefined && <span className="sr-only">{`, ${of}`}</span>}
      <input
        type="date"
        required={required}
        value={value}
        max="9999-12-31"
        onChange={(e) => onChange(e.target.value)}
        className={`${SELECT} mt-1`}
      />
    </label>
  )
}
