/** The answers to the questions of a launch (spec 018, FR-7), with the bounds of the server. */
import type { WorkflowQuestion } from '../../lib/api'

export const ANSWER_MAX: Readonly<Record<WorkflowQuestion['kind'], number>> = {
  short: 200,
  long: 4000,
}

/** Why the server would refuse this answer, or null. */
export function answerMistake({ kind, required }: WorkflowQuestion, answer: string): string | null {
  const length = answer.trim().length
  if (required && length === 0) return 'Répondez à cette question.'
  if (length > ANSWER_MAX[kind]) return 'Raccourcissez votre réponse.'
  return null
}

/**
 * The answers for the questions of a workflow that has changed: each follows its question, by its
 * words, then by its place when only the words changed. Nothing typed is lost as long as there is a
 * question for it.
 */
export function carryAnswers(
  before: readonly WorkflowQuestion[],
  answers: readonly string[],
  after: readonly WorkflowQuestion[],
): string[] {
  const left = new Map(before.map((question, i) => [i, question.text]))
  const take = (index: number | undefined): string | null => {
    if (index === undefined || !left.delete(index)) return null
    return answers[index] ?? ''
  }
  const sameWords = after.map(({ text }) => take([...left].find(([, t]) => t === text)?.[0]))
  return sameWords.map((answer, i) => answer ?? take(i) ?? '')
}
