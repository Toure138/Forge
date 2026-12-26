import { Legend, Name, type ViewProps, Written } from './parts'
import { barScale } from './scale'
import { barStyle } from './signs'

/** The same widths on every row: the bars compare from one to the other. */
const COLUMNS = 'grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-x-3 split:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]'

/** Lying bars, all from the same zero; the negative ones go the other way (FR-12). */
export function Bars({ chart: { series }, rows }: ViewProps) {
  const at = barScale(series.flatMap(({ values }) => [...values.values()].map(({ value }) => value)))
  const zero = at(0)
  return (
    <div className="space-y-3">
      <Legend
        series={series}
        sign={(i) => <span aria-hidden className={`h-3.5 w-6 shrink-0 ${barStyle(i)}`} />}
      />
      <div>
        <div aria-hidden className={`${COLUMNS} text-xs text-muted`}>
          <div className="relative h-5">
            <span className="absolute -translate-x-1/2" style={{ left: `${zero}%` }}>
              0
            </span>
          </div>
        </div>
        <ul aria-label="Valeurs" className="space-y-3 text-[0.9375rem] leading-snug">
          {rows.map(({ row, name }) => (
            <li key={row} className="space-y-1">
              <Name text={name} />
              {series.map((one, i) => {
                const value = one.values.get(row)
                const end = value === undefined ? zero : at(value.value)
                return (
                  <div key={one.column} className={`${COLUMNS} items-center`}>
                    <div aria-hidden className="relative h-5">
                      {end !== zero && (
                        <div
                          className={`absolute inset-y-0.5 min-w-px ${barStyle(i)}`}
                          style={{ left: `${Math.min(zero, end)}%`, width: `${Math.abs(end - zero)}%` }}
                        />
                      )}
                      <div className="absolute inset-y-0 w-px bg-edge" style={{ left: `${zero}%` }} />
                    </div>
                    <Written value={value} series={series.length > 1 ? one.name : undefined} />
                  </div>
                )
              })}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
