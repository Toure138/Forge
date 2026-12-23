import { type FormEvent, type ReactNode, useMemo, useState } from 'react'
import type { PartialAccess, RagFinal, RagStep } from '../../lib/api'
import { OUTCOME_MESSAGES, messageFor, partialAccessMessage } from '../../lib/errors'
import { modelRefLabel } from '../../lib/models'
import { DriveNoticeBanner } from '../drive/DriveNoticeBanner'
import { Icon } from '../layout/Icon'
import { AnswerText } from './AnswerText'
import { Citations } from './Citations'
import type { ChatMessage, RagAnswer, useChat } from './useChat'
import { OpenedAnswerContext, useCitationViewer } from './useCitationViewer'
import { useFollowEnd } from './useFollowEnd'

interface LayoutProps {
  orgId: string
  chat: ReturnType<typeof useChat>
  /** The title of an empty conversation, then a few words about the agent (plain text). */
  title: string
  lead?: string
  /** The choices of a new conversation, until the server has started it. */
  setup: ReactNode
  /** What the conversation covers, at its top. */
  scope?: ReactNode
  /** Under the message field. */
  footnote?: string
  /** The message of a refusal or of a failure; by default, the one of its code. */
  describeError?: (code: string) => string
  /** By default, the words of a conversation whose bases were chosen by the user. */
  describePartialAccess?: (access: PartialAccess) => string
  canSend: boolean
  /** The original of a cited document may be downloaded (`knowledge_bases:use`). */
  canDownload: boolean
  onSend: (text: string) => Promise<void>
  onNew: () => void
}

/** The thread of a conversation and its message field, whatever the agent. */
export function ConversationLayout({
  orgId,
  chat,
  title,
  lead,
  setup,
  scope,
  footnote,
  describeError,
  describePartialAccess = partialAccessMessage,
  canSend,
  canDownload,
  onSend,
  onNew,
}: LayoutProps) {
  const { messages, isStreaming, error, model } = chat
  const [input, setInput] = useState('')
  const thread = useFollowEnd(messages, error)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const text = input.trim()
    if (!text || isStreaming || !canSend) return
    setInput('')
    void onSend(text)
  }

  return (
    <div className="mr-(--source) flex min-h-0 flex-1 flex-col">
      <button
        type="button"
        onClick={onNew}
        className="absolute top-4 right-[calc(var(--source)+1rem)] inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover split:right-[calc(var(--source)+1.75rem)]"
      >
        <Icon name="add" />
        Nouveau
      </button>
      <div ref={thread} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-180 px-4 pt-6 pb-8 split:px-7">
          {scope && <div className="mb-6.5 text-sm text-pretty text-muted">{scope}</div>}
          {messages.length === 0 && (
            <div className="mb-7 pt-4 split:pt-12">
              <h2 className="text-[1.75rem] leading-tight font-bold break-words text-balance">
                {title}
              </h2>
              {lead !== undefined && (
                <p className="mt-2.5 max-w-[46ch] break-words whitespace-pre-line text-pretty text-muted">
                  {lead}
                </p>
              )}
            </div>
          )}
          {model === null && <div className="mb-8 space-y-6">{setup}</div>}
          <OpenedAnswerContext value={openedAnswer}>
            <div aria-live="polite">
              {messages.map((m, i) => (
                <Message
                  key={i}
                  orgId={orgId}
                  message={m}
                  pending={isStreaming && i === messages.length - 1}
                  describePartialAccess={describePartialAccess}
                  canDownload={canDownload}
                />
              ))}
            </div>
          </OpenedAnswerContext>
          {error !== null && (
            <p role="alert" className="text-danger">
              {describeError?.(error) ?? messageFor(error, { model: model?.display_name })}
            </p>
          )}
        </div>
      </div>
      <form onSubmit={onSubmit} className="mx-auto w-full max-w-180 px-4 pb-5 split:px-7">
        <div className="rounded-lg border border-edge bg-field has-[input:focus-visible]:outline-2 has-[input:focus-visible]:-outline-offset-1 has-[input:focus-visible]:outline-ink">
          <input
            className="w-full bg-transparent px-4 pt-3.5 pb-2 outline-none"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Votre message…"
            aria-label="Message"
          />
          <div className="flex items-center justify-between gap-3 pr-2 pb-2 pl-4">
            <div className="min-w-0 text-sm text-muted">
              {model !== null && <p className="truncate">Modèle : {modelRefLabel(model)}</p>}
            </div>
            <button
              type="submit"
              disabled={isStreaming || !input.trim() || !canSend}
              className="min-h-11 shrink-0 cursor-pointer rounded-full bg-brand px-4 text-[0.9375rem] font-semibold text-on-brand hover:bg-brand-hover disabled:cursor-default disabled:bg-control disabled:text-muted"
            >
              Envoyer
            </button>
          </div>
        </div>
        {footnote !== undefined && <p className="mt-2 text-[0.8125rem] text-muted">{footnote}</p>}
      </form>
    </div>
  )
}

const ANSWER = 'mb-9 text-[1.0625rem] leading-[1.75]'

function Message({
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
      return (
        <h2
          className={`mb-3 break-words whitespace-pre-wrap ${
            // A long text pasted as a question is not a title.
            message.content.length > 200
              ? 'font-medium'
              : 'text-[1.3125rem] leading-snug font-bold text-pretty'
          }`}
        >
          {message.content}
        </h2>
      )
    case 'assistant':
      return (
        <div className={ANSWER}>
          {message.tools.length > 0 && (
            <p className="mb-2 flex items-center gap-2 text-sm text-muted">
              <Icon name="tool" />
              <span className="min-w-0 break-words">{message.tools.join(', ')}</span>
            </p>
          )}
          <p className="break-words whitespace-pre-wrap">
            {message.content || (pending ? '…' : '')}
          </p>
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
 * The answer as the user may see it: the draft while it streams (plain text, its raw markers
 * included), then ONLY the verified answer (AC-60); nothing of the draft after a failure.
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
          {answer.draft === '' ? <p>…</p> : <AnswerText text={answer.draft} />}
        </div>
      )
    case 'failed':
      return null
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
  if (final.text.trim() === '') return <p>{OUTCOME_MESSAGES.not_found}</p>
  return (
    <div>
      <AnswerText
        text={final.text}
        citationNumbers={final.citations.map((c) => c.n)}
        openNumber={viewer.opened?.n}
        // T085: the citation takes the focus; closing it gives the focus back to this marker.
        onCite={(n, marker) => viewer.open(n, { returnTo: marker, moveFocus: true })}
      />
      {final.citations.length > 0 && (
        <>
          <p className="mt-4 mb-1 text-sm text-muted">
            {final.citations.length > 1
              ? `${final.citations.length} citations vérifiées`
              : 'Citation vérifiée'}
          </p>
          <Citations
            orgId={orgId}
            citations={final.citations}
            viewer={viewer}
            canDownload={canDownload}
          />
        </>
      )}
    </div>
  )
}
