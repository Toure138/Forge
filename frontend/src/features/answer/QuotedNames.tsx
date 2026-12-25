import { Fragment } from 'react'

/** « A », « B » et « C »: names from an answer, each in its own reading direction. */
export function QuotedNames({ names }: { names: readonly string[] }) {
  return names.map((name, i) => (
    <Fragment key={i}>
      {i > 0 && (i === names.length - 1 ? ' et ' : ', ')}« <bdi>{name}</bdi> »
    </Fragment>
  ))
}
