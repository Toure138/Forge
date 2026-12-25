import { type ComponentType, use } from 'react'
import { AnswerLink } from './AnswerLink'
import { CitationButton } from './CitationButton'
import { hiddenMadeVisible } from './invisible'
import { OpenedSource } from './openedSource'
import { type Inline, plainText } from './readAnswer'
import { withOpenedSentence } from './sentence'
import type { Views } from './views'

/** One component for each kind of text in a line (see `Views`). */
const INLINES: Views<Inline> = {
  text: ({ node }) => node.text,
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
  link: ({ node }) => (
    <AnswerLink address={node.address} text={plainText(node.children)}>
      <Inlines nodes={node.children} />
    </AnswerLink>
  ),
  break: () => <br />,
  source: function Source({ node: { n } }) {
    const { openNumber, onCite } = use(OpenedSource)
    if (onCite === undefined) return `[${n}]`
    return <CitationButton n={n} opened={n === openNumber} onCite={onCite} />
  },
  // As written, until its own component (T015).
  formula: ({ node }) => <span dir="ltr">{node.text}</span>,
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
