import { type ComponentType, use } from 'react'
import { AnswerLink } from './AnswerLink'
import { CitationButton } from './CitationButton'
import { Formula } from './Formula'
import { hiddenMadeVisible } from './invisible'
import { InProgress } from './inProgress'
import { OpenedSource } from './openedSource'
import { type Inline, plainText } from './readAnswer'
import { withOpenedSentence } from './sentence'
import type { Views } from './views'
import { wholeNumbers } from './wholeNumbers'

/** One component for each kind of text in a line (see `Views`). */
const INLINES: Views<Inline> = {
  text: ({ node }) => wholeNumbers(node.text),
  strong: ({ node }) => (
    <strong>
      <Inlines nodes={node.children} />
    </strong>
  ),
  emphasis: ({ node }) => (
    <em>
      <Inlines nodes={node.children} />
    </em>
  ),
  delete: ({ node }) => (
    <del>
      <Inlines nodes={node.children} />
    </del>
  ),
  code: ({ node }) => (
    <code dir="ltr" className="rounded-sm bg-control px-1 py-0.5 font-mono text-[0.9em]">
      {hiddenMadeVisible(node.text).map((piece, i) =>
        piece.hidden ? (
          <span key={i} className="rounded-sm border border-warn px-0.5 text-xs text-warn">
            {piece.text}
          </span>
        ) : (
          piece.text
        ),
      )}
    </code>
  ),
  link: function Link({ node }) {
    const text = plainText(node.children)
    const children = <Inlines nodes={node.children} />
    if (use(InProgress)) {
      // An address alone may still be the start of `[text](https://…)`: it has no form yet.
      if (text === node.address.address) return children
      return <span className="underline decoration-edge underline-offset-4">{children}</span>
    }
    return (
      <AnswerLink address={node.address} text={text}>
        {children}
      </AnswerLink>
    )
  },
  break: () => <br />,
  source: function Source({ node: { n } }) {
    const { openNumber, onCite } = use(OpenedSource)
    if (onCite === undefined) return `[${n}]`
    return <CitationButton n={n} opened={n === openNumber} onCite={onCite} />
  },
  formula: ({ node }) => <Formula text={node.text} />,
  pieces: ({ node }) => <Inlines nodes={node.children} />,
  cited: ({ node }) => (
    <span className="underline decoration-brand decoration-2 underline-offset-5">
      <Inlines nodes={node.children} />
    </span>
  ),
}

/** The texts of one paragraph, title or cell, with the sentence of the opened source underlined. */
export function Line({ nodes }: { nodes: readonly Inline[] }) {
  const { openNumber } = use(OpenedSource)
  return <Inlines nodes={openNumber === undefined ? nodes : withOpenedSentence(nodes, openNumber)} />
}

function Inlines({ nodes }: { nodes: readonly Inline[] }) {
  return nodes.map((node, i) => {
    const View = INLINES[node.type] as ComponentType<{ node: Inline }>
    return <View key={i} node={node} />
  })
}
