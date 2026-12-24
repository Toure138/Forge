import type { WorkflowQuestion } from '../../lib/api'
import { TextField } from './TextField'
import { ANSWER_MAX, answerMistake } from './launchAnswers'

interface Props {
  questions: readonly WorkflowQuestion[]
  answers: readonly string[]
  /** A launch was asked for: what is missing is said, until it is corrected. */
  checked: boolean
  onAnswer: (index: number, text: string) => void
}

/** The questions of « Demander », answered before the launch (FR-7). Their words are plain text. */
export function LaunchQuestions({ questions, answers, checked, onAnswer }: Props) {
  if (questions.length === 0) return null
  return (
    <section aria-labelledby="launch-questions" className="space-y-6">
      <h2 id="launch-questions" className="text-xl leading-snug font-bold">
        Vos réponses
      </h2>
      {questions.map((question, i) => (
        <TextField
          // Questions have no id, and two may have the same words.
          key={i}
          label={question.text}
          value={answers[i]}
          max={ANSWER_MAX[question.kind]}
          rows={question.kind === 'long' ? 4 : undefined}
          optional={!question.required}
          error={checked ? answerMistake(question, answers[i]) : null}
          onChange={(text) => onAnswer(i, text)}
        />
      ))}
    </section>
  )
}
