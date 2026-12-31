/**
 * The questions that the owner of an agent suggests (spec 015, FR-18): plain text, whatever they
 * hold (FR-20). Without `onChoose`, only shown: the preview of the form.
 */
export function SuggestedQuestions({
  questions,
  onChoose,
}: {
  questions: readonly string[]
  onChoose?: (question: string) => void
}) {
  return (
    <ul aria-label="Questions suggérées" className="mt-4 flex flex-wrap gap-2">
      {questions.map((question) => (
        <li key={question} className="max-w-full">
          {onChoose === undefined ? (
            <p className={QUESTION}>{question}</p>
          ) : (
            <button
              type="button"
              onClick={() => onChoose(question)}
              className={`${QUESTION} cursor-pointer hover:bg-control`}
            >
              {question}
            </button>
          )}
        </li>
      ))}
    </ul>
  )
}

const QUESTION =
  'min-h-11 rounded-lg border border-line px-3.5 py-2.5 text-left text-[0.9375rem] leading-snug text-balance wrap-anywhere'
