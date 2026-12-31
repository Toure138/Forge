import { CopyButton } from '../chat/CopyButton'
import { ListenButton } from './ListenButton'
import { withoutSources } from './withoutSources'

interface Props {
  /** The answer as it was written: its forms, its codes and its formulas are copied as they are. */
  text: string
  /** The numbers of its verified sources: with any, the person chooses to keep them or not. */
  citationNumbers?: readonly number[]
}

/** To copy a finished answer (FR-31), or to hear it (spec 050, FR-10). */
export function AnswerCopy({ text, citationNumbers = [] }: Props) {
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-2">
      {citationNumbers.length === 0 ? (
        <CopyButton text={text} subject="la réponse" />
      ) : (
        <>
          <CopyButton label="Copier avec les numéros" text={text} />
          <CopyButton
            label="Copier sans les numéros"
            text={() => withoutSources(text, citationNumbers)}
          />
        </>
      )}
      <ListenButton text={text} citationNumbers={citationNumbers} />
    </div>
  )
}
