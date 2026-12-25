import { Name, type ViewProps, Written } from './parts'

/** Each row as a name and its value, in large (FR-10): their units may differ. */
export function Indicators({ chart: { series }, rows }: ViewProps) {
  // Only for a table of two columns.
  const [{ values }] = series
  return (
    <dl className="grid gap-x-6 gap-y-4 split:grid-cols-2">
      {rows.map(({ row, name }) => (
        <div key={row} className="min-w-0 border-t border-line pt-2">
          <dt className="text-sm text-muted">
            <Name text={name} />
          </dt>
          <dd className="text-2xl leading-snug">
            <Written value={values.get(row)} />
          </dd>
        </div>
      ))}
    </dl>
  )
}
