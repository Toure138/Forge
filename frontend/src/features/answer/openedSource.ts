import { createContext } from 'react'
import type { CitationMarkers } from '../chat/AnswerText'

/** What the numbers of an answer open, and which one is opened: for its blocks, at any depth. */
export const OpenedSource = createContext<Pick<CitationMarkers, 'openNumber' | 'onCite'>>({})
