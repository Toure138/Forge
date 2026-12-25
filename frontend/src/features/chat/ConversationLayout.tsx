import { memo, useMemo, useState } from 'react'
import type { PartialAccess, RagFinal, RagStep } from '../../lib/api'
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
import { AnswerCopy } from '../answer/AnswerCopy'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { Icon } from '../layout/Icon'
import { VerifiedCitations } from './Citations'
import { ConversationFrame, type FrameProps, RequestTitle } from './ConversationFrame'
import { useRefusalMessage } from './refusal'
import type { AnswerNotice, ChatMessage, RagAnswer, useChat } from './useChat'
import { OpenedAnswerContext, useCitationViewer } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'

interface LayoutProps extends FrameProps {
  orgId: string
  chat: ReturnType<typeof useChat>
  /** The words of this screen for a refusal or a failure; null: those of its code. */
  describeError?: (code: string) => string | null
  /** By default, the words of a conversation whose bases were chosen by the user. */
  describePartialAccess?: (access: PartialAccess) => string
  /** The original of a cited document may be downloaded (`knowledge_bases:use`). */
  canDownload: boolean
}

/** The thread of a conversation and its message field, whatever the agent. */
export function ConversationLayout({
  orgId,
  chat,
  describeError,
  describePartialAccess = partialAccessMessage,
  canDownload,
  ...frame
}: LayoutProps) {
  const { messages, isStreaming, error, model, stop } = chat
  const refusalMessage = useRefusalMessage()
  const follow = useFollowEnd(messages, error)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])

  return (
    <ConversationFrame
      {...frame}
      isEmpty={messages.length === 0}
      isBusy={isStreaming}
      onStop={stop}
      announcement={announcementOf(messages.at(-1), isStreaming)}
      model={model}
      follow={follow}
    >
      <OpenedAnswerContext value={openedAnswer}>
        {messages.map((m, i) => (
          <Message
            key={m.id}
            orgId={orgId}
            message={m}
            pending={isStreaming && i === messages.length - 1}
            describePartialAccess={describePartialAccess}
            canDownload={canDownload}
          />
        ))}
      </OpenedAnswerContext>
      {error !== null && (
        <p role="alert" className="text-danger">
          {describeError?.(error.code) ?? refusalMessage(error, model?.display_name)}
        </p>
      )}
    </ConversationFrame>
  )
}

/** Never the text of the answer. A failure is told by its own `alert`. */
function announcementOf(last: ChatMessage | undefined, isStreaming: boolean): string {
  if (last === undefined || last.kind === 'user') return ''
  if (isStreaming) return 'Réponse en cours'
  const ending = last.kind === 'assistant' ? last.ending : last.answer.status
  if (ending === 'stopped') return 'Réponse arrêtée'
  if (ending === null) return last.kind === 'assistant' && last.content === '' ? '' : 'Réponse terminée'
  return ending === 'verified' ? 'Réponse terminée' : ''
}

const ANSWER = 'mb-9 text-[1.0625rem] leading-[1.75]'

/** Worked out again only when it changes: a new text concerns the last one only (AC-21). */
const Message = memo(function Message({
  orgId,
  message,
  pending,
  describePartialAccess,
  canDownload,
}: {
  orgId: string
  message: ChatMessage
  pending: boolean
  describePartialAccess: (access: PartialAccess) => string
  canDownload: boolean
}) {
  switch (message.kind) {
    case 'user':
      return <RequestTitle text={message.content} />
    case 'assistant':
      return (
        <div className={ANSWER}>
          {message.tools.length > 0 && (
            <p className="mb-2 flex items-center gap-2 text-sm text-muted">
              <Icon name="tool" />
              <span className="min-w-0 break-words">{message.tools.join(', ')}</span>
            </p>
          )}
          {message.content !== '' ? (
            <Answer text={message.content} inProgress={pending} />
          ) : (
            pending && <p>…</p>
          )}
          {message.notice !== null && <EndNotice notice={message.notice} />}
          {message.ending === 'stopped' && <Stopped hasText={message.content !== ''} />}
          {message.ending === 'cut' && (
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
        message.driveNotice === null
      ) {
        return null
      }
      return (
        <div className={`${ANSWER} space-y-3`}>
          {message.steps.length > 0 && (
            <Steps steps={message.steps} running={message.answer.status === 'streaming'} />
          )}
          {message.partialAccess !== null && (
            <p role="status" className="text-sm text-warn">
              {describePartialAccess(message.partialAccess)}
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

/** The steps of a run (FR-50): one per line while it lasts, then on a discreet line. */
function Steps({ steps, running }: { steps: readonly RagStep[]; running: boolean }) {
  return (
    <ol
      aria-label="Étapes"
      className={`flex text-muted ${
        running ? 'flex-col gap-1.5 text-[0.9375rem]' : 'flex-wrap gap-x-4 gap-y-0.5 text-[0.8125rem]'
      }`}
    >
      {steps.map((step, i) => {
        const now = running && i === steps.length - 1
        return (
          <li
            key={i}
            className={`flex min-w-0 items-center leading-normal ${running ? 'gap-2.5' : 'gap-1.5'} ${now ? 'text-ink' : ''}`}
          >
            <Icon
              name={now ? 'running' : 'check'}
              className={`${running ? 'size-4' : 'size-3.5'} ${now ? 'motion-safe:animate-spin' : ''}`}
            />
            <span className="min-w-0 break-words">{stepLabel(step)}</span>
          </li>
        )
      })}
    </ol>
  )
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count > 1 ? many : one}`
}

/** FR-50: what the run is doing, in French (« 6 passages trouvés dans 2 documents »). */
function stepLabel(step: RagStep): string {
  switch (step.name) {
    case 'retrieval':
      if (step.status === 'start') {
        return step.query === undefined
          ? 'Recherche dans les documents…'
          : `Recherche : ${step.query}`
      }
      if (step.passages === 0) return 'Aucun passage trouvé'
      return `${plural(step.passages, 'passage trouvé', 'passages trouvés')} dans ${plural(step.documents, 'document', 'documents')}`
    case 'contextualization':
      return 'Compréhension de la question…'
    case 'rephrasing':
      return 'Nouvelle formulation…'
    case 'generation':
      return 'Génération de la réponse…'
    case 'verification':
      return 'Vérification des citations…'
  }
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
  switch (answer.status) {
    case 'streaming':
      return (
        <div className="text-muted">
          {answer.draft === '' ? <p>…</p> : <Answer text={answer.draft} inProgress />}
        </div>
      )
    case 'failed':
      return null
    case 'stopped':
      return <Stopped hasText={false} />
    case 'verified':
      return (
        <VerifiedAnswer
          orgId={orgId}
          final={answer.final}
          conversationId={answer.conversationId}
          canDownload={canDownload}
        />
      )
  }
}

function VerifiedAnswer({
  orgId,
  final,
  conversationId,
  canDownload,
}: {
  orgId: string
  final: RagFinal
  conversationId: string
  canDownload: boolean
}) {
  const viewer = useCitationViewer(orgId, conversationId, final.message_id)
  // FR-45, FR-48: no answer at all, its message instead ("" from the server).
  if (final.outcome === 'no_source' || final.outcome === 'no_documents') {
    return <p>{OUTCOME_MESSAGES[final.outcome]}</p>
  }
  if (final.text.trim() === '') {
    // Cut before anything that can be verified: « not found » would be false.
    return final.truncated ? <AnswerCut /> : <p>{OUTCOME_MESSAGES.not_found}</p>
  }
  const numbers = final.citations.map((c) => c.n)
  return (
    <div>
      <Answer
        text={final.text}
        citationNumbers={numbers}
        openNumber={viewer.opened?.n}
        // T085: the citation takes the focus; closing it gives the focus back to this marker.
        onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
      />
      {final.truncated && <AnswerCut />}
      <div className="mt-3">
        <AnswerCopy text={final.text} citationNumbers={numbers} />
      </div>
      <VerifiedCitations
        orgId={orgId}
        citations={final.citations}
        viewer={viewer}
        canDownload={canDownload}
      />
    </div>
  )
}
