import type { ReactNode } from 'react'
import type { DrawnChart, Series, Value } from '../chartOf'
import { directionOf } from '../direction'

/*
 * What the views of a table share. Every name and value comes from the answer: React text only, in
 * its own reading direction.
 */

/** A few columns, and the places of the rows in the order to show them. */
export interface ViewProps {
  chart: DrawnChart
  rows: readonly { row: number; name: string; day?: number }[]
}

/** On two lines at most: it is whole in the table. */
export function Name({ text }: { text: string }) {
  return (
    <span dir={directionOf([{ type: 'text', text }])} className="line-clamp-2 wrap-anywhere">
      {text}
    </span>
  )
}

/** As written in the answer; an absent value is said, never drawn as a zero (FR-12). */
export function Written({ value, series }: { value: Value | undefined; series?: string }) {
  return (
    <span className="wrap-anywhere">
      {series !== undefined && <span className="sr-only">{`${series} : `}</span>}
      {value === undefined ? (
        <span className="text-muted">non renseigné</span>
      ) : (
        <bdi className="font-medium">{value.text}</bdi>
      )}
    </span>
  )
}

/** The series by their signs, when there are several: one alone is named by the title. */
export function Legend({ series, sign }: { series: readonly Series[]; sign: (i: number) => ReactNode }) {
  if (series.length < 2) return null
  return (
    <ul aria-label="Séries" className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
      {series.map(({ column, name }, i) => (
        <li key={column} className="flex min-w-0 items-center gap-2">
          {sign(i)}
          <Name text={name} />
        </li>
      ))}
    </ul>
  )
}
