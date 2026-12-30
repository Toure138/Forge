import { type ReactNode, useId, useMemo } from 'react'
import {
  type AnalysisFinal,
  type CalculationRef,
  type MissionFinal,
  type PlannedDocument,
  type WebSource,
  checkResultFile,
  downloadResultFile,
} from '../../lib/api'
import { OUTCOME_MESSAGES, limitsSentence } from '../../lib/errors'
import { Answer } from '../answer/Answer'
import { Gallery } from '../answer/Gallery'
import { CalculatedNumbers } from '../answer/calculated'
import { ResultFiles } from '../files/ResultFiles'
import { Calculations } from './Calculations'
import { CopyButton } from './CopyButton'
import { Readings } from './Readings'
import { SentToWeb } from './SentToWeb'
import { Sources } from './Sources'
import { useArrival } from './useArrival'
import { useCalculations } from './useCalculations'
import { useCitationViewer } from './useCitationViewer'

const NONE: readonly CalculationRef[] = []
const NO_PAGES: readonly WebSource[] = []

interface Props {
  orgId: string
  conversationId: string
  /** Those approved, in the order of the plan, or those that a Mission found. */
  documents: readonly Pick<PlannedDocument, 'document_id' | 'name'>[]
  /** The name of their list. */
  documentsLabel?: string
  final: AnalysisFinal | MissionFinal
  /** The title, when it says more than whether the result is whole. */
  heading?: string
  /** Of a Mission: its calculations can be opened (spec 035). */
  missionId?: string
  /** Of a Mission that gives a presentation (spec 036). */
  slides?: boolean
  /** What else says how the result was made. */
  children?: ReactNode
}

/**
 * The result of an analysis (spec 012, FR-9, FR-10, FR-12) or of a Mission (spec 033): first what is missing, and how each
 * document was read, then the verified text and its citations. A document not read is said so,
 * never why: nobody can tell a failure from a right taken away. The focus comes here when it
 * appears.
 */
export function AnalysisResult({
  orgId,
  conversationId,
  documents,
  documentsLabel = "Documents de l'analyse",
  final,
  heading = final.incomplete ? 'Résultat incomplet' : 'Résultat',
  missionId,
  slides = false,
  children,
}: Props) {
  const titleId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const web = 'web' in final ? final.web : null
  const pages = web?.sources ?? NO_PAGES
  const viewer = useCitationViewer(
    orgId,
    conversationId,
    final.message_id,
    final.citations,
    pages,
  )
  const refs = missionId !== undefined && 'calculations' in final ? final.calculations : NONE
  const calculations = useCalculations(refs)
  const calculated = useMemo(() => new Set(refs.map(({ n }) => n)), [refs])
  const onCite = (n: number, returnTo: HTMLElement) =>
    calculations.has(n)
      ? calculations.open(n, returnTo)
      : viewer.open(n, { returnTo, moveFocus: true })
  const text = final.text.trim() === '' ? null : final.text
  const readingOf = new Map(final.readings.map((r) => [r.document_id, r.reading]))
  // A document of which nothing was said is never shown as read.
  const read = documents.map(({ document_id, name }) => ({
    document_id,
    name,
    reading: readingOf.get(document_id) ?? 'unread',
  }))

  return (
    <section aria-labelledby={titleId} className="space-y-5 pt-2">
      <div className="space-y-3">
        <h3
          id={titleId}
          ref={title}
          tabIndex={-1}
          className={`scroll-my-6 text-xl leading-snug font-bold outline-none ${final.incomplete ? 'text-warn' : ''}`}
        >
          {heading}
        </h3>
        {final.limits.length > 0 && <p>{limitsSentence(final.limits)}</p>}
        {final.truncated && <p>Le texte ci-dessous a été coupé avant la fin.</p>}
        {children}
        {read.length > 0 && (
          <Readings label={documentsLabel} documents={read} open={final.incomplete} />
        )}
        <SentToWeb web={web} />
      </div>

      {text === null ? (
        <p>{OUTCOME_MESSAGES[final.outcome === 'no_source' ? 'no_source' : 'not_found']}</p>
      ) : (
        <CalculatedNumbers value={calculated}>
          <div className="text-[1.0625rem] leading-[1.75]">
            <Answer
              text={text}
              blocks={final.blocks}
              citationNumbers={[...[...final.citations, ...pages].map((c) => c.n), ...calculated]}
              openNumber={viewer.opened?.n ?? calculations.opened?.n}
              onCite={onCite}
            />
          </div>
          <Gallery
            orgId={orgId}
            blocks={final.blocks}
            sources={final.citations}
            openNumber={viewer.opened?.n}
            onCite={onCite}
          />
          <CopyButton text={text} />
        </CalculatedNumbers>
      )}
      {missionId !== undefined && (
        <Calculations orgId={orgId} missionId={missionId} calculations={calculations} />
      )}
      {text !== null && final.outcome === 'answered' && (
        <ResultFiles
          check={() => checkResultFile(orgId, conversationId, final.message_id)}
          make={(format, choice) =>
            downloadResultFile(orgId, conversationId, final.message_id, { format, ...choice })
          }
          hasSources={final.citations.length + pages.length + refs.length > 0}
          slides={slides}
        />
      )}
      {/* `Sources` lies over the frame of the chat: nothing around it may be positioned. */}
      <Sources
        orgId={orgId}
        sources={final.citations}
        pages={pages}
        viewer={viewer}
        canDownload // these agents are offered only with `knowledge_bases:use`
      />
    </section>
  )
}
