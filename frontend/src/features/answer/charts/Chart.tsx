import { Fragment, type ReactNode, useId, useState } from 'react'
import type { ChartView } from '../../../lib/api'
import { TOGGLE } from '../../agents/styles'
import { QuotedNames, ShortName } from '../QuotedNames'
import { type ChartKind, type Drawing, type Value, chartsOf, isOf } from '../chartOf'
import { Line } from '../inlines'
import { Bars } from './Bars'
import { Curve } from './Curve'
import { Indicators } from './Indicators'
import type { ViewProps } from './parts'

const VIEWS: Record<ChartView, { name: string; View: (props: ViewProps) => ReactNode }> = {
  bars: { name: 'Barres', View: Bars },
  curve: { name: 'Courbe', View: Curve },
  indicators: { name: 'Indicateurs', View: Indicators },
}

interface Props {
  /** With at least one chart of this kind. */
  drawing: Drawing
  kind: ChartKind
  /** The rows of the table as they are sorted, all of them. */
  order: readonly number[]
}

/**
 * The numbers of a table seen otherwise (spec 027, FR-10 to FR-13): only what the table says, as it
 * says it. No scale is graduated: its numbers would be in no source (FR-5).
 */
export function Chart({ drawing, kind, order }: Props) {
  const titleId = useId()
  const summaryId = useId()
  const { label, leftOut } = drawing
  const [chosen, setChosen] = useState(0)
  /** The kind asked for; until then, the first one that the server gives. */
  const [asked, setAsked] = useState<ChartView>()
  const charts = chartsOf(drawing.charts, kind)
  const chart = charts[chosen]
  const views = chart.views.filter(isOf(kind))
  const view = asked !== undefined && views.includes(asked) ? asked : views[0]
  const { name: viewName, View } = VIEWS[view]
  const rows = order.flatMap((row) => {
    const drawn = drawing.rows.get(row)
    return drawn === undefined ? [] : [{ row, ...drawn }]
  })
  // Whatever the sort of the table: a curve goes with the time (FR-19).
  if (view === 'curve') rows.sort((a, b) => (a.day ?? 0) - (b.day ?? 0))
  const sources = [...new Set(chart.series.flatMap((one) => one.sources))].sort((a, b) => a - b)

  return (
    <div className="space-y-4 px-3 py-4">
      {charts.length > 1 && (
        <Choice label="Colonne à voir">
          {charts.map(({ series }, i) => (
            <Option key={i} chosen={i === chosen} onChoose={() => setChosen(i)}>
              {series.map(({ name }) => name).join(', ')}
            </Option>
          ))}
        </Choice>
      )}
      {views.length > 1 && (
        <Choice label="Genre du graphique">
          {views.map((one) => (
            <Option key={one} chosen={one === view} onChoose={() => setAsked(one)}>
              {VIEWS[one].name}
            </Option>
          ))}
        </Choice>
      )}
      <figure aria-labelledby={titleId} aria-describedby={summaryId} className="space-y-3">
        <figcaption className="space-y-1">
          <p id={titleId} className="font-semibold wrap-anywhere">
            {chart.series.map(({ name, column }, i) => (
              <Fragment key={column}>
                {i > 0 && ', '}
                <ShortName name={name} />
              </Fragment>
            ))}
            {label !== '' && (
              <>
                {' par '}
                <ShortName name={label} />
              </>
            )}
          </p>
          <p id={summaryId} className="text-sm wrap-anywhere text-muted">
            {viewName}. <Summary chart={chart} rows={rows} />
          </p>
        </figcaption>
        <View chart={chart} rows={rows} />
        <div className="space-y-1 text-sm text-muted">
          {drawing.origin === 'sources' ? (
            <p>
              Chiffres retrouvés dans les sources{' '}
              <Line nodes={sources.map((n) => ({ type: 'source', n }))} />
            </p>
          ) : (
            <p>{drawing.origin === 'message' ? 'Chiffres de votre message' : 'Chiffres de la réponse, non vérifiés'}</p>
          )}
          {leftOut.length > 0 && (
            <p className="wrap-anywhere">
              {leftOut.length > 1 ? 'Lignes' : 'Ligne'} <QuotedNames names={leftOut} />{' '}
              {leftOut.length > 1 ? 'non dessinées' : 'non dessinée'}.
            </p>
          )}
        </div>
      </figure>
    </div>
  )
}

function Choice({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-x-5">
      {children}
    </div>
  )
}

interface OptionProps {
  chosen: boolean
  onChoose: () => void
  children: ReactNode
}

const Option = ({ chosen, onChoose, children }: OptionProps) => (
  <button type="button" aria-pressed={chosen} onClick={onChoose} className={TOGGLE}>
    <span dir="auto" className="line-clamp-2 wrap-anywhere">
      {children}
    </span>
  </button>
)

/** « 5 valeurs, de 800 € (Bail Est) à 1 234,50 € (Bail Sud). » The first and the last of equals. */
function Summary({ chart: { series, views }, rows }: ViewProps) {
  const values = rows
    .flatMap(({ row, name }) =>
      series.map((one) => ({
        value: one.values.get(row),
        of: series.length > 1 ? [name, one.name] : [name],
      })),
    )
    .filter((one): one is Told => one.value !== undefined)
    .sort((a, b) => a.value.value - b.value.value)
  const least = values.at(0)
  const greatest = values.at(-1)
  if (least === undefined || greatest === undefined || least === greatest) return '1 valeur.'
  // Indicators that cannot be bars may have several units: 12 months are not less than 900 €.
  if (views.every(isOf('indicators'))) return `${values.length} valeurs.`
  return (
    <>
      {values.length} valeurs, de <Told {...least} /> à <Told {...greatest} />.
    </>
  )
}

interface Told {
  value: Value
  /** The names of its row, and of its column if there are several. */
  of: string[]
}

const Told = ({ value, of }: Told) => (
  <>
    <bdi>{value.text}</bdi> (
    {of.map((name, i) => (
      <Fragment key={i}>
        {i > 0 && ', '}
        <ShortName name={name} />
      </Fragment>
    ))}
    )
  </>
)
