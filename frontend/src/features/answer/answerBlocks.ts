import { createContext } from 'react'
import type { AnswerBlock, GalleryBlock, GivenBlock } from '../../lib/api'

/** What the server gives to draw the tables of a verified answer: for them, at any depth. */
export const AnswerBlocks = createContext<readonly AnswerBlock[]>([])

/** The blocks that go with a table: the gallery goes under the answer (spec 028). */
export const isOfATable = (block: GivenBlock): block is AnswerBlock => 'state' in block

export const isTheGallery = (block: GivenBlock): block is GalleryBlock => 'items' in block

/** Whether the question asked for a chart: it is then seen first (spec 065). */
export const ChartAsked = createContext(false)
