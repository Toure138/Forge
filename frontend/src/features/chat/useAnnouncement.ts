import { useState } from 'react'
import { STATE_WORDS, type Step, stepLabel } from './steps'
import type { ChatMessage } from './useChat'

const NONE: readonly Step[] = []

/**
 * What a screen reader hears of the last answer (spec 025, AC-19; spec 026, AC-17): where it is,
 * and each step that changes, said once. Never its text.
 */
export function useAnnouncement(last: ChatMessage | undefined, isStreaming: boolean): string {
  const id = last?.id
  const steps = last === undefined || last.kind === 'user' ? NONE : last.steps
  const place = placeOf(last, isStreaming)
  const [said, setSaid] = useState({ id, steps, place, text: place })

  if (said.id === id && said.steps === steps && said.place === place) return said.text
  // An older answer is the last one again after a refusal: its steps are not told twice.
  const before = said.id === id ? said.steps : isStreaming ? NONE : steps
  const news = steps.filter((step, i) => !sameLine(before[i], step)).map(sentence)
  const moved = said.id !== id || said.place !== place
  if (moved && place !== '') news.push(place)
  const text = moved || news.length > 0 ? news.join('. ') : said.text
  setSaid({ id, steps, place, text })
  return text
}

function sameLine(before: Step | undefined, step: Step): boolean {
  return before !== undefined && sentence(before) === sentence(step)
}

function sentence(step: Step): string {
  return `${stepLabel(step)}, ${STATE_WORDS[step.state].toLowerCase()}`
}

/** A failure is told by its own `alert`. */
function placeOf(last: ChatMessage | undefined, isStreaming: boolean): string {
  if (last === undefined || last.kind === 'user') return ''
  if (isStreaming) return 'Réponse en cours'
  const ending = last.kind === 'assistant' ? last.ending : last.answer.status
  if (ending === 'stopped') return 'Réponse arrêtée'
  if (ending === null) return last.kind === 'assistant' && last.content === '' ? '' : 'Réponse terminée'
  return ending === 'verified' ? 'Réponse terminée' : ''
}
