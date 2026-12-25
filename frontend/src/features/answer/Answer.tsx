import { useMemo } from 'react'
import type { CitationMarkers } from '../chat/AnswerText'
import { BlockBoundary } from './BlockBoundary'
import { BlockView, Paragraph } from './blocks'
import { OpenedSource } from './openedSource'
import { readAnswer } from './readAnswer'

interface Props extends CitationMarkers {
  /** The answer, untrusted (a model's text). */
  text: string
}

const NONE: readonly number[] = []

/**
 * An answer put in form, the same way everywhere (spec 025, FR-1): the text is read as a tree, and
 * the tree becomes React elements. No HTML exists at any time (ADR-0017).
 */
export function Answer({ text, citationNumbers = NONE, openNumber, onCite }: Props) {
  const opened = useMemo(() => ({ openNumber, onCite }), [openNumber, onCite])
  // Without what opens a source, its number is only text.
  const blocks = readAnswer(text, onCite === undefined ? NONE : citationNumbers)
  return (
    <OpenedSource value={opened}>
      <div className="space-y-4 break-words">
        {blocks.map(({ block, source, written }, i) => (
          <BlockBoundary key={i} source={source} fallback={<Paragraph nodes={written} />}>
            <BlockView block={block} />
          </BlockBoundary>
        ))}
      </div>
    </OpenedSource>
  )
}
