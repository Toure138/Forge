import { type ComponentType, type ReactNode, use } from 'react'
import { CodeBlock } from './CodeBlock'
import { TableBlock } from './TableBlock'
import { type Direction, directionOf, directionOfBlocks } from './direction'
import { InProgress } from './inProgress'
import { Line } from './inlines'
import type { Block, Inline } from './readAnswer'
import type { Views } from './views'

/** One component for each kind of block (see `Views`). */
const BLOCKS: Views<Block> = {
  paragraph: ({ node }) => <Paragraph dir={directionOf(node.children)} nodes={node.children} />,
  heading: ({ node }) => (
    <Heading level={node.level} dir={directionOf(node.children)}>
      <Line nodes={node.children} />
    </Heading>
  ),
  list: ({ node }) => {
    const dir = directionOfBlocks([node])
    const items = node.items.map(({ number, checked, blocks }, i) => {
      const content = blocks.map((block, j) =>
        // A list is one block: its texts follow its direction.
        block.type === 'paragraph' ? (
          <Paragraph key={j} nodes={block.children} />
        ) : (
          <BlockView key={j} block={block} />
        ),
      )
      return checked === undefined ? (
        // The number written, never one counted again: « 3. » stays 3.
        <li key={i} value={number} className="space-y-1">
          {content}
        </li>
      ) : (
        <li key={i} value={number} className="flex items-baseline gap-2">
          {/* Read only: it is a text of the model, not a task of Forge. */}
          <input
            type="checkbox"
            checked={checked}
            disabled
            aria-label={checked ? 'Fait' : 'À faire'}
            className="shrink-0 translate-y-0.5"
          />
          <div className="min-w-0 space-y-1">{content}</div>
        </li>
      )
    })
    return node.ordered ? (
      <ol dir={dir} className="list-decimal space-y-1 ps-8">
        {items}
      </ol>
    ) : (
      <ul dir={dir} className="list-disc space-y-1 ps-6">
        {items}
      </ul>
    )
  },
  quote: ({ node }) => (
    <blockquote dir={directionOfBlocks([node])} className="space-y-3 border-s-3 border-edge ps-4">
      <Blocks blocks={node.blocks} />
    </blockquote>
  ),
  code: function Code({ node: { text, language, closed } }) {
    return <CodeBlock code={text} language={language} growing={use(InProgress) && !closed} />
  },
  table: ({ node }) => <TableBlock table={node} />,
  separator: () => <hr className="border-edge" />,
}

/** One block, whatever its kind. */
export function BlockView({ block }: { block: Block }) {
  // The key says which kind it is, but TypeScript does not follow it.
  const View = BLOCKS[block.type] as ComponentType<{ node: Block }>
  return <View node={block} />
}

export function Blocks({ blocks }: { blocks: readonly Block[] }) {
  return blocks.map((block, i) => <BlockView key={i} block={block} />)
}

export function Paragraph({ nodes, dir }: { nodes: readonly Inline[]; dir?: Direction }) {
  return (
    <p dir={dir} className="whitespace-pre-wrap">
      <Line nodes={nodes} />
    </p>
  )
}

interface HeadingProps {
  /** As written: 1 for `#`. */
  level: number
  dir: Direction | undefined
  children: ReactNode
}

/** The page has its title (h1) and each question is one (h2): those of an answer come below. */
function Heading({ level, dir, children }: HeadingProps) {
  switch (level) {
    case 1:
      return (
        <h3 dir={dir} className="pt-2 text-xl leading-snug font-bold text-pretty">
          {children}
        </h3>
      )
    case 2:
      return (
        <h4 dir={dir} className="pt-2 text-lg leading-snug font-bold text-pretty">
          {children}
        </h4>
      )
    case 3:
      return (
        <h5 dir={dir} className="pt-1 leading-snug font-bold text-pretty">
          {children}
        </h5>
      )
    default:
      return (
        <h6 dir={dir} className="pt-1 leading-snug font-semibold text-pretty">
          {children}
        </h6>
      )
  }
}
