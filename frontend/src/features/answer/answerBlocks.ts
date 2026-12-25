import { createContext } from 'react'
import type { AnswerBlock } from '../../lib/api'

/** What the server gives to draw the tables of a verified answer: for them, at any depth. */
export const AnswerBlocks = createContext<readonly AnswerBlock[]>([])
