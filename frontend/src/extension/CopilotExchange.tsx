import { useEffect, useMemo, useRef, useState } from 'react'
import type { CitationView, CitedSource } from '../lib/api'
import {
  ANSWER_CUT,
  ANSWER_STOPPED,
  CITATION_STATUS_MESSAGES,
  OUTCOME_MESSAGES,
  UNSOURCED,
  errorMessage,
} from '../lib/errors'
import { ACTION_LABELS } from '../lib/forge'
import { MODE_LABELS } from '../lib/choice'
import { formatAddress } from '../lib/knowledgeBases'
import { BUTTON, MAIN_BUTTON } from '../features/agents/styles'
import { Answer } from '../features/answer/Answer'
import { AnswerCopy } from '../features/answer/AnswerCopy'
import { type CopilotFinal, type InForge, openCitation } from './copilotApi'
import { FORGE_ORIGIN } from './origin'
import type { Exchange } from './useCopilot'

const THIS_PAGE = 'Cette page'
const NOT_IN_THE_PAGE = 'Je ne trouve pas cette information dans cette page.'

/** One question, and its answer: a draft that copies and opens nothing, then the checked one. */
export function CopilotExchange({
  orgId,
  exchange,
  canAnswer,
  onAnswerHere,
}: {
  orgId: string
  exchange: Exchange
  canAnswer: boolean
  onAnswerHere: () => void
}) {
  const { question, site, status, inForge, text, final, error } = exchange
  const title = useRef<HTMLHeadingElement>(null)
  return (
    <section aria-label={question} className="space-y-2">
      <h2 ref={title} tabIndex={-1} className="outline-offset-2 font-semibold break-words whitespace-pre-wrap">{question}</h2>
      {site !== null && <p className="text-sm break-all text-muted">Page : {site}</p>}
      {status === 'running' && (text === '' ? <p aria-hidden>…</p> : <Answer text={text} inProgress />)}
      {status === 'elsewhere' && inForge !== null && (
        <InForgeCard
          question={question}
          inForge={inForge}
          refused={error}
          canAnswer={canAnswer}
          onAnswerHere={() => {
            title.current?.focus() // the card goes
            onAnswerHere()
          }}
        />
      )}
      {status === 'stopped' && <p className="text-muted">{ANSWER_STOPPED}</p>}
      {status === 'failed' && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      {final !== null && (
        <Final
          orgId={orgId}
          threadId={exchange.threadId}
          isPageAlone={site !== null && final.citations.length === 0}
          final={final}
        />
      )}
    </section>
  )
}

/**
 * What the link of this browser does not do (spec 040, FR-20). The request goes by the clipboard,
 * never in an address, which a history keeps.
 */
function InForgeCard({
  question,
  inForge,
  refused,
  canAnswer,
  onAnswerHere,
}: {
  question: string
  inForge: InForge
  /** Why it could not be answered here. */
  refused: string | null
  canAnswer: boolean
  onAnswerHere: () => void
}) {
  const [copied, setCopied] = useState<boolean | null>(null)
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => title.current?.focus(), [])

  const open = async () => {
    const isCopied = await navigator.clipboard.writeText(question).then(
      () => true,
      () => false,
    )
    setCopied(isCopied)
    window.open(FORGE_ORIGIN, '_blank', 'noopener,noreferrer')
  }
  const what = inForge === 'mission' ? MODE_LABELS.mission : ACTION_LABELS[inForge]
  return (
    <section aria-label="À faire dans Forge" className="space-y-3 rounded-lg border border-line p-3">
      <h3 ref={title} tabIndex={-1} className="font-semibold outline-none">
        {what} : cela se fait dans Forge.
      </h3>
      {refused !== null && (
        <p role="alert" className="text-danger">
          {refused}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => void open()} className={MAIN_BUTTON}>
          Copier et ouvrir Forge
        </button>
        <button
          type="button"
          aria-disabled={!canAnswer}
          onClick={() => canAnswer && onAnswerHere()}
          className={`${BUTTON} aria-disabled:text-muted`}
        >
          Répondre ici
        </button>
      </div>
      <p role="status" className="text-sm">
        {copied === true && 'Demande copiée : collez-la dans Forge.'}
        {copied === false && "La demande n'a pas pu être copiée."}
      </p>
    </section>
  )
}

interface FinalProps {
  orgId: string
  threadId: string | null
  isPageAlone: boolean
  final: CopilotFinal
}

function Final({ orgId, threadId, isPageAlone, final }: FinalProps) {
  const { outcome, citations, page_excerpts, message_id } = final
  const [opened, setOpened] = useState<number | null>(null)
  const [found, setFound] = useState<CitationView | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const title = useRef<HTMLParagraphElement>(null)
  const back = useRef<HTMLElement | null>(null)
  const turn = useRef(0)
  const numbers = useMemo(
    () => [...citations, ...page_excerpts].map(({ n }) => n).sort((a, b) => a - b),
    [citations, page_excerpts],
  )

  if (outcome === 'not_found' && isPageAlone) return <p>{NOT_IN_THE_PAGE}</p>
  if (outcome === 'acted') return null // only in the history of Forge (spec 043)
  if (outcome !== 'answered' && outcome !== 'unsourced') return <p>{OUTCOME_MESSAGES[outcome]}</p>

  const open = (n: number, from: HTMLElement) => {
    const mine = ++turn.current
    back.current = from
    setOpened(n)
    setFound(null)
    setFailure(null)
    requestAnimationFrame(() => title.current?.focus())
    if (page_excerpts.some((excerpt) => excerpt.n === n) || threadId === null) return
    // Read again at each opening: the rights are those of now.
    openCitation(orgId, threadId, message_id, n).then(
      (view) => mine === turn.current && setFound(view),
      (error: unknown) => mine === turn.current && setFailure(errorMessage(error)),
    )
  }
  const close = () => {
    turn.current++
    setOpened(null)
    back.current?.focus()
  }
  const source = citations.find(({ n }) => n === opened)
  const excerpt = page_excerpts.find(({ n }) => n === opened)

  return (
    <div className="space-y-3">
      {outcome === 'unsourced' && <p className="text-sm font-semibold text-warn">{UNSOURCED}</p>}
      <Answer
        text={final.text}
        blocks={final.blocks}
        citationNumbers={numbers}
        openNumber={opened ?? undefined}
        onCite={open}
      />
      {final.truncated && <p className="text-sm text-warn">{ANSWER_CUT}</p>}
      {numbers.length > 0 && (
        <ul aria-label="Sources" className="space-y-1 text-sm">
          {numbers.map((n) => (
            <li key={n}>
              <button
                type="button"
                aria-expanded={opened === n}
                onClick={(e) => (opened === n ? close() : open(n, e.currentTarget))}
                className="min-h-11 w-full cursor-pointer rounded-lg px-2 text-left break-words hover:bg-control aria-expanded:bg-control"
              >
                {n}. {nameOf(citations.find((c) => c.n === n))}
              </button>
            </li>
          ))}
        </ul>
      )}
      {opened !== null && (
        <section
          aria-label={`Source ${opened}`}
          onKeyDown={(e) => e.key === 'Escape' && close()}
          className="space-y-2 rounded-lg border border-line p-3 text-sm"
        >
          <p ref={title} tabIndex={-1} className="font-semibold break-words outline-offset-2">
            Source {opened} : {nameOf(source)}
          </p>
          {excerpt !== undefined && <Extract text={excerpt.text} />}
          {excerpt === undefined && failure === null && found === null && <p role="status">Ouverture…</p>}
          {failure !== null && (
            <p role="alert" className="text-danger">
              {failure}
            </p>
          )}
          {found !== null &&
            (found.status === 'available' ? (
              <Extract text={found.citation.text} />
            ) : (
              <p className="text-warn">{CITATION_STATUS_MESSAGES[found.status]}</p>
            ))}
          <button type="button" onClick={close} className={BUTTON}>
            Fermer
          </button>
        </section>
      )}
      <AnswerCopy text={final.text} citationNumbers={numbers} />
    </div>
  )
}

/** A passage of a page or of a base, untrusted: text only. */
function Extract({ text }: { text: string }) {
  return <p className="max-h-72 overflow-y-auto font-serif break-words whitespace-pre-wrap">{text}</p>
}

function nameOf(source: CitedSource | undefined): string {
  if (source === undefined) return THIS_PAGE
  const place = formatAddress(source.address)
  return place === '' ? source.document_name : `${source.document_name} · ${place}`
}
