import { CopyButton } from '../chat/CopyButton'
import { withoutSources } from './withoutSources'

interface Props {
  /** The answer as it was written: its forms, its codes and its formulas are copied as they are. */
  text: string
  /** The numbers of its verified sources: with any, the person chooses to keep them or not. */
  citationNumbers?: readonly number[]
}

/** To copy a finished answer (FR-31). */
export function AnswerCopy({ text, citationNumbers = [] }: Props) {
  if (citationNumbers.length === 0) return <CopyButton text={text} subject="la réponse" />
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-2">
      <CopyButton label="Copier avec les numéros" text={text} />
      <CopyButton
        label="Copier sans les numéros"
        text={() => withoutSources(text, citationNumbers)}
      />
    </div>
  )
}
