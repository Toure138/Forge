import { Legend, Name, type ViewProps, Written } from './parts'
import { curveScale, dayScale } from './scale'
import { pointStyle } from './signs'

/**
 * Lines from date to date (FR-12): the dates are at their true distance, and a line stops where a
 * value is absent. The drawing says the smallest and the greatest value, and the zero if it is
 * there; every value is written in the list below, where thirty of them do not overlap (FR-13).
 */
export function Curve({ chart: { series }, rows }: ViewProps) {
  const values = series
    .flatMap((one) => [...one.values.values()])
    .sort((a, b) => a.value - b.value)
  const { at, fromZero } = curveScale(values.map(({ value }) => value))
  const across = dayScale(rows.map(({ day = 0 }) => day))
  const down = (value: number) => 100 - at(value)
  const [least, ...others] = values
  const greatest = others.at(-1)
  const ends = greatest === undefined || greatest.value === least.value ? [least] : [least, greatest]

  return (
    <div className="space-y-3">
      <Legend
        series={series}
        sign={(i) => <Point series={i} />}
      />
      {!fromZero && <p className="text-sm">L'échelle ne part pas de zéro.</p>}
      <div
        aria-hidden
        className="grid grid-cols-[4.5rem_minmax(0,1fr)_0.75rem] gap-x-3 py-3 text-xs text-muted split:grid-cols-[7rem_minmax(0,1fr)_0.75rem]"
      >
        <div className="relative">
          {ends.map(({ text, value }) => (
            <bdi
              key={value}
              className="absolute right-0 max-w-full -translate-y-1/2 truncate"
              style={{ top: `${down(value)}%` }}
            >
              {text}
            </bdi>
          ))}
        </div>
        <svg className="h-48 w-full overflow-visible">
          {ends.map(({ value }) => (
            <line key={value} x2="100%" y1={`${down(value)}%`} y2={`${down(value)}%`} className="stroke-line" />
          ))}
          {fromZero && <line x2="100%" y1={`${down(0)}%`} y2={`${down(0)}%`} className="stroke-edge" />}
          {series.map((one, i) => {
            const { colour, shape } = pointStyle(i)
            const points = rows.map(({ row, day = 0 }) => {
              const value = one.values.get(row)
              return value && { row, x: `${across(day)}%`, y: `${down(value.value)}%` }
            })
            return (
              <g key={one.column} className={colour}>
                {points.map((point, j) => {
                  const before = points[j - 1]
                  if (point === undefined || before === undefined) return null
                  const { x: x2, y: y2 } = point
                  return (
                    <line key={point.row} x1={before.x} y1={before.y} x2={x2} y2={y2} stroke="currentColor" strokeWidth={2} />
                  )
                })}
                {points.map(
                  (point) =>
                    point && (
                      <svg key={point.row} x={point.x} y={point.y} className="overflow-visible">
                        <path d={shape} fill="currentColor" className="stroke-page" />
                      </svg>
                    ),
                )}
              </g>
            )
          })}
        </svg>
        <div className="relative">
          {fromZero && (
            <span className="absolute -translate-y-1/2" style={{ top: `${down(0)}%` }}>
              0
            </span>
          )}
        </div>
        <div className="col-start-2 mt-3 flex justify-between gap-4">
          {[rows.at(0), rows.at(-1)].map((end, i) => (
            <bdi key={i} className="truncate">
              {end?.name}
            </bdi>
          ))}
        </div>
      </div>
      <ul aria-label="Valeurs" className="divide-y divide-line text-[0.9375rem] leading-snug">
        {rows.map(({ row, name }) => (
          <li key={row} className="flex flex-wrap justify-between gap-x-5 gap-y-1 py-1.5">
            <Name text={name} />
            <span className="flex flex-wrap gap-x-5 gap-y-1">
              {series.map((one, i) => (
                <span key={one.column} className="flex items-center gap-1.5">
                  {series.length > 1 && <Point series={i} />}
                  <Written value={one.values.get(row)} series={series.length > 1 ? one.name : undefined} />
                </span>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The sign of a series, beside its name or its value. */
function Point({ series }: { series: number }) {
  const { colour, shape } = pointStyle(series)
  return (
    <svg aria-hidden viewBox="-8 -8 16 16" className={`size-4 shrink-0 ${colour}`}>
      <path d={shape} fill="currentColor" />
    </svg>
  )
}
