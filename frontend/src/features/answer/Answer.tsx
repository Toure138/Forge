import { memo, useMemo, useState } from 'react'
import type { AnswerBlock as TableBlock, GivenBlock } from '../../lib/api'
import type { CitationMarkers } from '../chat/AnswerText'
import { AnswerBlocks, isOfATable } from './answerBlocks'
import { BlockBoundary } from './BlockBoundary'
import { BlockView, Paragraph } from './blocks'
import { growingAnswer } from './growingAnswer'
import { InProgress } from './inProgress'
import { OpenedSource } from './openedSource'
import { type AnswerBlock, readAnswer } from './readAnswer'

interface Props extends CitationMarkers {
  /** The answer, untrusted (a model's text). */
  text: string
  /** It still arrives, or is a draft: its numbers, links, copies and exports do nothing (FR-25). */
  inProgress?: boolean
  /** What the server gives beside the verified text, to draw its tables (spec 027). */
  blocks?: readonly GivenBlock[]
}

const NONE: readonly number[] = []
const NO_BLOCKS: readonly TableBlock[] = []

/**
 * An answer put in form, the same way everywhere (spec 025, FR-1): the text is read as a tree, and
 * the tree becomes React elements. No HTML exists at any time (ADR-0017).
 */
export function Answer({
  text,
  inProgress = false,
  blocks: given = NO_BLOCKS,
  citationNumbers = NONE,
  openNumber,
  onCite: whenFinished,
}: Props) {
  const onCite = inProgress ? undefined : whenFinished
  // A chart opens its sources (FR-8): without that, as in a draft, there is none. A direct answer
  // has no source to open (spec 065).
  const canOpen = onCite !== undefined
  const drawn = useMemo(
    () =>
      inProgress
        ? NO_BLOCKS
        : given.filter(isOfATable).filter((block) => canOpen || (block.state !== 'invalid' && block.origin !== 'sources')),
    [canOpen, given, inProgress],
  )
  const opened = useMemo(() => ({ openNumber, onCite }), [openNumber, onCite])
  // It only remembers what it has read: the same text always gives the same blocks.
  const [readGrowing] = useState(growingAnswer)
  // Once finished, the answer is read whole. Without what opens a source, its number is only text.
  const blocks = inProgress
    ? readGrowing(text)
    : readAnswer(text, onCite === undefined ? NONE : citationNumbers)
  return (
    <InProgress value={inProgress}>
      <OpenedSource value={opened}>
        <div className="space-y-4 break-words">
          <AnswerBlocks value={drawn}>
            {blocks.map((block, i) => (
              <SameBlock key={i} {...block} />
            ))}
          </AnswerBlocks>
        </div>
      </OpenedSource>
    </InProgress>
  )
}

/**
 * A block, left as it is while the rest of the answer arrives (FR-24). Its text alone does not say
 * that it is the same: what follows may close a form, so what was read is compared too.
 */
const SameBlock = memo(
  function SameBlock({ block, source, written }: AnswerBlock) {
    return (
      <BlockBoundary source={source} fallback={<Paragraph nodes={written} />}>
        <BlockView block={block} />
      </BlockBoundary>
    )
  },
  (before, after) =>
    before.block === after.block ||
    (before.source === after.source && JSON.stringify(before.block) === JSON.stringify(after.block)),
)
