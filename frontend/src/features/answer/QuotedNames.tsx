import { Fragment } from 'react'

const LONGEST = 60

/** A name inside a sentence or a title, in its own reading direction. It is whole in the table. */
export function ShortName({ name }: { name: string }) {
  const signs = [...name]
  return <bdi>{signs.length > LONGEST ? `${signs.slice(0, LONGEST).join('')}…` : name}</bdi>
}

/** « A », « B » et « C »: names from an answer. */
export function QuotedNames({ names }: { names: readonly string[] }) {
  return names.map((name, i) => (
    <Fragment key={i}>
      {i > 0 && (i === names.length - 1 ? ' et ' : ', ')}« <ShortName name={name} /> »
    </Fragment>
  ))
}
