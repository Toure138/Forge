import { type ReactNode, useContext, useId, useMemo } from 'react'
import {
  type AnalysisFinal,
  type CalculationRef,
  type MissionFinal,
  type NoEmails,
  type PlannedDocument,
  type ResultExportKind,
  checkMissionExport,
  checkResultFile,
  downloadResultFile,
  exportMission,
} from '../../lib/api'
import { NO_EMAILS_LABELS } from '../../lib/emails'
import { OUTCOME_MESSAGES, limitsSentence } from '../../lib/errors'
import { Answer } from '../answer/Answer'
import { Gallery } from '../answer/Gallery'
import { CalculatedNumbers } from '../answer/calculated'
import { ResultFiles } from '../files/ResultFiles'
import { ResultExportAllowed } from '../files/allowed'
import { ResultExport } from '../workflows/ResultExport'
import { Calculations } from './Calculations'
import { CopyButton } from './CopyButton'
import { MissionEmails } from './MissionEmails'
import { Readings } from './Readings'
import { NotCalled, SentToWeb } from './SentToWeb'
import { Sources } from './Sources'
import { numbersOf, othersOf } from './groupSources'
import { useArrival } from './useArrival'
import { useCalculations } from './useCalculations'
import { useCitationViewer } from './useCitationViewer'

const NONE: readonly CalculationRef[] = []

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
  /** Of a Mission: where the person wants it (spec 044, Q6). */
  deposit?: ResultExportKind | null
  /** The emails that it prepared (spec 041), or why there is none. */
  emails?: NoEmails | 'prepared' | null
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
  deposit = null,
  emails = null,
  children,
}: Props) {
  const titleId = useId()
  const title = useArrival<HTMLHeadingElement>()
  const web = 'web' in final ? final.web : null
  const outside = 'outside' in final ? final.outside : null
  const others = useMemo(() => othersOf(web, outside, missionId), [web, outside, missionId])
  const mayExport = useContext(ResultExportAllowed)
  const viewer = useCitationViewer(
    orgId,
    conversationId,
    final.message_id,
    final.citations,
    others,
  )
  const refs = missionId !== undefined && 'calculations' in final ? final.calculations : NONE
  const calculations = useCalculations(refs)
  const calculated = useMemo(() => new Set(refs.map(({ n }) => n)), [refs])
  const onCite = (n: number, returnTo: HTMLElement) =>
    calculations.has(n)
      ? calculations.open(n, returnTo)
      : viewer.open(n, { returnTo, moveFocus: true })
  const numbers = [...final.citations.map((c) => c.n), ...numbersOf(others), ...calculated]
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
        <NotCalled outside={outside} />
      </div>

      {text === null ? (
        <p>{OUTCOME_MESSAGES[final.outcome === 'no_source' ? 'no_source' : 'not_found']}</p>
      ) : (
        <CalculatedNumbers value={calculated}>
          <div className="text-[1.0625rem] leading-[1.75]">
            <Answer
              text={text}
              blocks={final.blocks}
              citationNumbers={numbers}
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
          hasSources={numbers.length > 0}
          slides={slides}
        />
      )}
      {missionId !== undefined && text !== null && final.outcome === 'answered' && (
        <ResultExport
          allowed={mayExport}
          text={text}
          cited={numbers}
          wished={deposit}
          check={() => checkMissionExport(orgId, conversationId, final.message_id)}
          send={(sending) => exportMission(orgId, conversationId, final.message_id, sending)}
        />
      )}
      {missionId !== undefined && emails === 'prepared' && (
        <MissionEmails orgId={orgId} missionId={missionId} />
      )}
      {emails !== null && emails !== 'prepared' && (
        <p className="text-pretty text-warn">{NO_EMAILS_LABELS[emails]}</p>
      )}
      {/* `Sources` lies over the frame of the chat: nothing around it may be positioned. */}
      <Sources
        orgId={orgId}
        sources={final.citations}
        others={others}
        viewer={viewer}
        canDownload // these agents are offered only with `knowledge_bases:use`
      />
    </section>
  )
}
