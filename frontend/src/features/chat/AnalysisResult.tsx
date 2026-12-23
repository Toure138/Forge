import { useId, useState } from 'react'
import type {
  AnalysisFinal,
  AnalysisLimit,
  DocumentReading,
  PlannedDocument,
} from '../../lib/api'
import { ANALYSIS_LIMIT_LABELS, OUTCOME_MESSAGES } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import { VerifiedCitations } from './Citations'
import { RichText } from './RichText'
import { useArrival } from './useArrival'
import { useCitationViewer } from './useCitationViewer'

interface Props {
  orgId: string
  conversationId: string
  /** The documents approved, in the order of the plan. */
  documents: readonly PlannedDocument[]
  final: AnalysisFinal
}

/**
 * The result of an analysis (spec 012, FR-9, FR-10, FR-12): first what is missing, and how each
 * document was read, then the verified text and its citations. A document not read is said so,
 * never why: nobody can tell a failure from a right taken away. The focus comes here when it
 * appears.
 */
export function AnalysisResult({ orgId, conversationId, documents, final }: Props) {
  const titleId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const viewer = useCitationViewer(orgId, conversationId, final.message_id)
  const text = final.text.trim() === '' ? null : final.text

  return (
    <section aria-labelledby={titleId} className="space-y-5 pt-2">
      <div className="space-y-3">
        <h3
          id={titleId}
          ref={title}
          tabIndex={-1}
          className={`scroll-my-6 text-xl leading-snug font-bold outline-none ${final.incomplete ? 'text-warn' : ''}`}
        >
          {final.incomplete ? 'Résultat incomplet' : 'Résultat'}
        </h3>
        {final.limits.length > 0 && <p>{limitsSentence(final.limits)}</p>}
        {final.truncated && <p>Le texte ci-dessous a été coupé avant la fin.</p>}
        <Readings documents={documents} final={final} />
      </div>

      {text === null ? (
        <p>{OUTCOME_MESSAGES[final.outcome === 'no_source' ? 'no_source' : 'not_found']}</p>
      ) : (
        <>
          <div className="text-[1.0625rem] leading-[1.75]">
            <RichText
              text={text}
              citationNumbers={final.citations.map((c) => c.n)}
              openNumber={viewer.opened?.n}
              onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
            />
          </div>
          <CopyButton text={text} />
        </>
      )}
      {/* `Citations` lies over the frame of the chat: nothing around it may be positioned. */}
      <div>
        <VerifiedCitations
          orgId={orgId}
          citations={final.citations}
          viewer={viewer}
          canDownload // the Analyst is offered only with `knowledge_bases:use`
        />
      </div>
    </section>
  )
}

function limitsSentence(limits: readonly AnalysisLimit[]): string {
  const names = limits.map((limit) => ANALYSIS_LIMIT_LABELS[limit]).join(', ')
  return `${limits.length > 1 ? 'Limites atteintes' : 'Limite atteinte'} : ${names}.`
}

const READING_LABELS: Readonly<Record<DocumentReading, string>> = {
  full: 'lu en entier',
  partial: 'lu en partie',
  unread: 'non lu',
}
const MANY_LABELS: Readonly<Record<DocumentReading, string>> = {
  full: 'lus en entier',
  partial: 'lus en partie',
  unread: 'non lus',
}

/** How many documents were read whole, in part or not at all, and which ones (FR-9). */
function Readings({ documents, final }: Pick<Props, 'documents' | 'final'>) {
  const readingOf = new Map(final.readings.map((r) => [r.document_id, r.reading]))
  // A document of which nothing was said is never shown as read.
  const read = documents.map(({ document_id: id, name }) => ({
    id,
    name,
    reading: readingOf.get(id) ?? 'unread',
  }))
  const counts = (['full', 'partial', 'unread'] as const).flatMap((reading) => {
    const count = read.filter((d) => d.reading === reading).length
    return count === 0 ? [] : `${count} ${(count > 1 ? MANY_LABELS : READING_LABELS)[reading]}`
  })
  return (
    <details open={final.incomplete} className="rounded-lg border border-line">
      <summary className="cursor-pointer rounded-lg px-4 py-3 hover:bg-control">
        <span className="font-semibold">Documents : </span>
        <span>{counts.join(', ')}</span>
      </summary>
      <ul aria-label="Documents de l'analyse" className="px-4 pb-2 text-[0.9375rem]">
        {read.map(({ id, name, reading }) => (
          <li
            key={id}
            className="flex justify-between gap-4 border-t border-line py-2 leading-snug"
          >
            <span className="min-w-0 wrap-anywhere">{name}</span>{' '}
            <span className={`shrink-0 ${reading === 'full' ? 'text-muted' : 'text-warn'}`}>
              {READING_LABELS[reading]}
            </span>
          </li>
        ))}
      </ul>
    </details>
  )
}

/** Copies the text as it was received, its citation numbers included. */
function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')

  const copy = async () => {
    setState('idle')
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      // Refused by the browser, or absent (a page without HTTPS).
      setState('failed')
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" onClick={() => void copy()} className={BUTTON}>
        Copier
      </button>
      {state === 'failed' ? (
        <p role="alert" className="text-sm text-danger">
          La copie a échoué. Sélectionnez le texte pour le copier vous-même.
        </p>
      ) : (
        <p role="status" className="text-sm text-muted">
          {state === 'copied' && 'Texte copié.'}
        </p>
      )}
    </div>
  )
}
