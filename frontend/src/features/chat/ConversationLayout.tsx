import { memo, useMemo, useState, type ReactNode } from 'react'
import type { CalculationRef, PartialAccess } from '../../lib/api'
import {
  ANSWER_CUT,
  ANSWER_INCOMPLETE,
  ANSWER_STOPPED,
  OUTCOME_MESSAGES,
  STOPPED_BY_LIMIT,
  partialAccessMessage,
  stoppedMessage,
} from '../../lib/errors'
import { Answer } from '../answer/Answer'
import { ChartAsked } from '../answer/answerBlocks'
import { asksForChart } from '../answer/asksForChart'
import { CalculatedNumbers } from '../answer/calculated'
import { Gallery } from '../answer/Gallery'
import { AnswerCopy } from '../answer/AnswerCopy'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { ConfirmationCard } from './ConfirmationCard'
import { ExternalCall } from './ExternalCall'
import { AnswerSteps } from './AnswerSteps'
import { filesNotReadyMessage, partlyReadMessage } from './attachmentWords'
import { Calculations } from './Calculations'
import { calculationFailedMessage } from './calculationWords'
import { ConversationFrame, type FrameProps, RequestTitle } from './ConversationFrame'
import { Sources } from './Sources'
import { type OtherModels, TryAgain } from './TryAgain'
import { useRefusalMessage } from './refusal'
import { useAnnouncement } from './useAnnouncement'
import { useCalculations } from './useCalculations'
import { type AnswerNotice, type ChatMessage, type RagAnswer, type useChat, mayHaveActed } from './useChat'
import { MakeAssistantButton } from './MakeAssistantButton'
import { OpenedAnswerContext, useCitationViewer } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'

const NONE: readonly CalculationRef[] = []

interface LayoutProps extends FrameProps {
  orgId: string
  chat: ReturnType<typeof useChat>
  /** The words of this screen for a refusal or a failure; null: those of its code. */
  describeError?: (code: string) => string | null
  /** By default, the words of a conversation whose bases were chosen by the user. */
  describePartialAccess?: (access: PartialAccess) => string
  /** The original of a cited document may be downloaded (`knowledge_bases:use`). */
  canDownload: boolean
  past?: ReactNode
  /** What another model starts again with, `onChoose` being given the question that failed; none:
   * only the same model may try again (spec 058). */
  otherModels?: (Omit<OtherModels, 'orgId' | 'failed' | 'onChoose'> & {
    onChoose: (modelId: string, question: string) => Promise<boolean>
  }) | null
}

/** The thread of a conversation and its message field, whatever the agent. */
export function ConversationLayout({
  orgId,
  chat,
  describeError,
  describePartialAccess = partialAccessMessage,
  canDownload,
  past,
  otherModels = null,
  ...frame
}: LayoutProps) {
  const { messages, isStreaming, error, model, stop } = chat
  const refusalMessage = useRefusalMessage()
  const follow = useFollowEnd(messages, error)
  const announcement = useAnnouncement(messages.at(-1), isStreaming)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])
  const [givenBack, setGivenBack] = useState(frame.givenBack)
  const question = lastQuestion(messages)
  /** Refused by a limit: the question goes back to the field. */
  const retry = async (sent: Promise<boolean>) => {
    if (!(await sent) && question !== null) setGivenBack({ text: question })
  }

  return (
    <ConversationFrame
      {...frame}
      givenBack={givenBack}
      isEmpty={messages.length === 0 && past === undefined}
      isBusy={isStreaming}
      onStop={stop}
      announcement={announcement}
      model={model}
      follow={follow}
    >
      <OpenedAnswerContext value={openedAnswer}>
        {past}
        {messages.map((m, i) => (
          <ChartAsked key={m.id} value={asked(messages[i - 1])}>
            <Message
              orgId={orgId}
              message={m}
              pending={isStreaming && i === messages.length - 1}
              describePartialAccess={describePartialAccess}
              canDownload={canDownload}
            />
          </ChartAsked>
        ))}
        {chat.confirmation && <ConfirmationCard key={chat.confirmation.event.confirmation_id} confirmation={chat.confirmation.event} onDecide={chat.decide} disabled={isStreaming} />}
      </OpenedAnswerContext>
      {error !== null && (
        <p role="alert" className="text-danger">
          {describeError?.(error.code) ?? refusalMessage(error, model?.display_name)}
        </p>
      )}
      {error !== null && question !== null && !mayHaveActed(messages.at(-1)) && (
        <TryAgain
          code={error.code}
          onAgain={() => void retry(chat.again())}
          others={
            otherModels && {
              ...otherModels,
              orgId,
              failed: model?.id ?? null,
              onChoose: (modelId) => void retry(otherModels.onChoose(modelId, question)),
            }
          }
        />
      )}
    </ConversationFrame>
  )
}

function lastQuestion(messages: readonly ChatMessage[]): string | null {
  const last = messages.findLast((m) => m.kind === 'user')
  return last?.kind === 'user' ? last.content : null
}

/** Whether the message before an answer, its question, asked for a chart. */
const asked = (before: ChatMessage | undefined) =>
  before?.kind === 'user' && asksForChart(before.content)

const RAG_PROGRESS = {
  streaming: 'running',
  verified: 'done',
  failed: 'broken',
  stopped: 'broken',
} as const satisfies Record<RagAnswer['status'], unknown>

function progressOf(
  { ending, notice }: Extract<ChatMessage, { kind: 'assistant' }>,
  pending: boolean,
): 'running' | 'done' | 'broken' {
  if (pending) return 'running'
  return ending !== null || notice?.code === 'spending_limit_reached' ? 'broken' : 'done'
}

const ANSWER = 'mb-9 text-[1.0625rem] leading-[1.75]'

/** Worked out again only when it changes: a new text concerns the last one only (AC-21). */
export const Message = memo(function Message({
  orgId,
  message,
  pending,
  describePartialAccess = partialAccessMessage,
  canDownload,
}: {
  orgId: string
  message: ChatMessage
  pending: boolean
  describePartialAccess?: (access: PartialAccess) => string
  canDownload: boolean
}) {
  switch (message.kind) {
    case 'user':
      return <RequestTitle text={message.content} />
    case 'assistant':
      return (
        <div className={ANSWER}>
          {message.steps.length > 0 && (
            <div className="mb-3">
              <AnswerSteps steps={message.steps} answer={progressOf(message, pending)} />
            </div>
          )}
          {message.externalCalls?.map((call) => <ExternalCall key={call.call_id} call={call} server={message.toolServer} />)}
          {message.externalUnavailable && <p role="status" className="text-warn">{message.externalUnavailable === 'not_connected'
            ? 'Vous n’êtes plus connecté à cette application. Reconnectez-vous depuis « Applications ».'
            : 'Les outils externes sont indisponibles pour cette conversation.'}</p>}
          {message.content !== '' ? (
            <Answer text={message.content} blocks={message.blocks} inProgress={pending} />
          ) : (
            pending && <p>…</p>
          )}
          {message.notice !== null && <EndNotice notice={message.notice} />}
          {message.ending === 'stopped' && <Stopped hasText={message.content !== ''} />}
          {message.stoppedAction && <p role="status" className="text-warn">Un appel d'action déjà envoyé ne peut pas être annulé chez le serveur.</p>}
          {message.ending === 'cut' && message.content !== '' && (
            <p className={`${MENTION} font-semibold`}>{ANSWER_INCOMPLETE}</p>
          )}
          {message.content !== '' && !pending && (
            <div className="mt-3">
              <AnswerCopy text={message.content} />
            </div>
          )}
        </div>
      )
    case 'rag':
      // A run refused before its stream, or failed without any step: nothing to show.
      if (
        message.answer.status === 'failed' &&
        message.steps.length === 0 &&
        message.partialAccess === null &&
        message.filesNotReady === undefined &&
        message.driveNotice === null
      ) {
        return null
      }
      return (
        <div className={`${ANSWER} space-y-3`}>
          {message.steps.length > 0 && (
            <AnswerSteps steps={message.steps} answer={RAG_PROGRESS[message.answer.status]} />
          )}
          {message.partialAccess !== null && (
            <p role="status" className="text-sm text-warn">
              {describePartialAccess(message.partialAccess)}
            </p>
          )}
          {message.filesNotReady !== undefined && (
            <p role="status" className="text-sm text-warn">
              {filesNotReadyMessage(message.filesNotReady)}
            </p>
          )}
          {message.partlyRead !== undefined && (
            <p role="status" className="text-sm text-warn">
              {partlyReadMessage(
                message.partlyRead.read,
                message.partlyRead.total,
                message.answer.status === 'verified' &&
                  (message.answer.final.calculations?.length ?? 0) > 0,
              )}
            </p>
          )}
          {message.calculationFailed !== undefined && (
            <p role="status" className="text-sm text-warn">
              {calculationFailedMessage(message.calculationFailed)}
            </p>
          )}
          {message.driveNotice !== null && <DriveNoticeBanner notice={message.driveNotice} />}
          <RagAnswerView orgId={orgId} answer={message.answer} canDownload={canDownload} />
        </div>
      )
  }
})

const MENTION = 'mt-3 text-[0.9375rem] leading-normal text-pretty text-warn'

/** Spec 013, FR-12, FR-13: under the text already written, which stays. */
function EndNotice({ notice }: { notice: AnswerNotice }) {
  const refusalMessage = useRefusalMessage()
  if (notice.code === 'answer_truncated') return <AnswerCut />
  return (
    <div role="status" className={MENTION}>
      <p className="font-semibold">{STOPPED_BY_LIMIT}</p>
      <p>{refusalMessage(notice)}</p>
    </div>
  )
}

function AnswerCut() {
  return (
    <p role="status" className={`${MENTION} font-semibold`}>
      {ANSWER_CUT}
    </p>
  )
}

/** Spec 025, FR-30. Told to a screen reader by the announcement of the conversation. */
function Stopped({ hasText }: { hasText: boolean }) {
  return (
    <p className={MENTION}>
      <strong className="font-semibold">{ANSWER_STOPPED}</strong> {stoppedMessage(hasText)}
    </p>
  )
}

/**
 * The answer as the user may see it: the draft while it streams (its raw markers included, nothing
 * to click on), then ONLY the verified answer (AC-60); nothing of the draft after a failure.
 */
function RagAnswerView({
  orgId,
  answer,
  canDownload,
}: {
  orgId: string
  answer: RagAnswer
  canDownload: boolean
}) {
  if (answer.status === 'failed') return null
  if (answer.status === 'stopped') return <Stopped hasText={false} />
  return <DocumentAnswer orgId={orgId} answer={answer} canDownload={canDownload} />
}

/**
 * The draft, then the verified answer, in the same elements: a reader who has scrolled up keeps
 * their place when the steps fold above (FR-26), because the browser holds on to what it shows.
 */
function DocumentAnswer({
  orgId,
  answer,
  canDownload,
}: {
  orgId: string
  answer: Extract<RagAnswer, { status: 'streaming' | 'verified' }>
  canDownload: boolean
}) {
  const verified = answer.status === 'verified' ? answer : null
  const viewer = useCitationViewer(
    orgId,
    verified?.conversationId ?? '',
    verified?.final.message_id ?? '',
    verified?.final.citations,
  )
  const refs = verified?.final.calculations ?? NONE
  const calculations = useCalculations(refs)
  const calculated = useMemo(() => new Set(refs.map(({ n }) => n)), [refs])
  if (answer.status === 'streaming') {
    return (
      <CalculatedNumbers value={calculated}>
        <div className="text-muted">
          {answer.draft === '' ? <p>…</p> : <Answer text={answer.draft} inProgress />}
        </div>
      </CalculatedNumbers>
    )
  }
  const { final } = answer
  const made = (
    <Calculations
      orgId={orgId}
      of={{ conversationId: answer.conversationId, messageId: final.message_id }}
      calculations={calculations}
    />
  )
  // FR-45, FR-48: no answer at all, its message instead ("" from the server).
  if (final.outcome === 'no_source' || final.outcome === 'no_documents') {
    return (
      <div className="space-y-3">
        <p>{OUTCOME_MESSAGES[final.outcome]}</p>
        {made}
      </div>
    )
  }
  if (final.text.trim() === '') {
    // Cut before anything that can be verified: « not found » would be false.
    return final.truncated ? <AnswerCut /> : <p>{OUTCOME_MESSAGES.not_found}</p>
  }
  const numbers = [...final.citations.map((c) => c.n), ...calculated]
  // T085: the citation takes the focus; closing it gives the focus back to this marker.
  const onCite = (n: number, returnTo: HTMLElement) =>
    calculations.has(n)
      ? calculations.open(n, returnTo)
      : viewer.open(n, { returnTo, moveFocus: true })
  return (
    <CalculatedNumbers value={calculated}><div>
      <Answer
        text={final.text}
        blocks={final.blocks}
        citationNumbers={numbers}
        openNumber={viewer.opened?.n ?? calculations.opened?.n}
        onCite={onCite}
      />
      {refs.length > 0 && <div className="mt-3">{made}</div>}
      {final.truncated && <AnswerCut />}
      <Gallery
        orgId={orgId}
        blocks={final.blocks}
        sources={final.citations}
        openNumber={viewer.opened?.n}
        onCite={onCite}
      />
      <div className="mt-3 flex flex-wrap gap-x-3 gap-y-2">
        <AnswerCopy text={final.text} citationNumbers={numbers} />
        <MakeAssistantButton messageId={final.message_id} />
      </div>
      <Sources
        orgId={orgId}
        sources={final.citations}
        viewer={viewer}
        canDownload={canDownload}
      />
    </div></CalculatedNumbers>
  )
}
