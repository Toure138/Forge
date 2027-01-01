import { type DragEvent, type ReactNode, useContext, useEffect, useRef, useState } from 'react'
import type { ModelRef } from '../../lib/api'
import { BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { Composer, type ComposerProps } from './Composer'
import { ConversationChangedContext } from './chatDraft'
import type { FollowEnd } from './useFollowEnd'

/** What the screen of an agent says around its conversation. */
export interface FrameProps extends ComposerProps {
  /** The question of an empty conversation, then what the owner of the agent wrote (plain text). */
  title: string
  lead?: string
  /** What the conversation covers, at its top. */
  scope?: ReactNode
  /** « Nouveau », or the words of a trial: those shown, and the whole name of the button. */
  newButton?: { text: string; name: string }
  /** Under the message field. */
  footnote?: string
  onNew: () => void
  /** The files of the conversation (spec 017), above the message field. */
  attachments?: ReactNode
  /** Files dropped anywhere on the conversation; none: it takes none. */
  onDropFiles?: (files: File[]) => void
}

interface Props extends FrameProps {
  isEmpty: boolean
  /** An answer is on its way: nothing can be sent. */
  isBusy: boolean
  onStop?: () => void
  /** Where the answer and its steps are, for a screen reader: never its text. */
  announcement?: string
  /** The model of the conversation; null until the server has started it. */
  model: ModelRef | null
  follow: FollowEnd
  /** The exchanges. */
  children: ReactNode
}

const NEW = { text: 'Nouveau', name: 'Nouveau' }

/**
 * The place of a conversation, « Nouveau » and the message field, whatever the agent. Empty, the
 * field is in the middle of the screen; then at the bottom, without leaving its place in the tree:
 * it keeps its text and its focus (spec 016, FR-2).
 */
export function ConversationFrame({
  title,
  lead,
  scope,
  footnote,
  newButton = NEW,
  suggestions,
  onNew,
  attachments,
  onDropFiles,
  isEmpty,
  announcement,
  follow: { thread, away, toEnd },
  children,
  ...composer
}: Props) {
  const end = useRef<HTMLDivElement>(null)
  const [isOver, setIsOver] = useState(false)
  const [conversation, setConversation] = useState(0)

  // It is then in the list of the recent ones; its first question gives it its title.
  const onChanged = useContext(ConversationChangedContext)
  const { model, isBusy } = composer
  const before = useRef({ model, isBusy })
  useEffect(() => {
    const was = before.current
    before.current = { model, isBusy }
    if (model !== null && (was.model === null || (was.isBusy && !isBusy))) onChanged()
  }, [model, isBusy, onChanged])

  const onDragOver = (e: DragEvent) => {
    if (onDropFiles === undefined || !e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    setIsOver(true)
  }

  const onDrop = (e: DragEvent) => {
    setIsOver(false)
    if (onDropFiles === undefined || e.dataTransfer.files.length === 0) return
    e.preventDefault()
    onDropFiles(Array.from(e.dataTransfer.files))
  }

  return (
    <div
      onDragOver={onDragOver}
      onDragLeave={() => setIsOver(false)}
      onDrop={onDrop}
      className={`mr-(--source) flex min-h-0 flex-1 flex-col ${isEmpty ? 'overflow-y-auto [scrollbar-gutter:stable]' : ''} ${isOver ? 'outline-2 -outline-offset-2 outline-ink outline-dashed' : ''}`}
    >
      <button
        type="button"
        aria-label={newButton.name}
        onClick={() => {
          setConversation((n) => n + 1)
          onNew()
        }}
        className={`${newButton === NEW ? 'max-split:size-11 max-split:justify-center split:px-4' : 'px-4'} absolute top-4 right-[calc(var(--source)+1rem)] inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full bg-control text-[0.9375rem] font-medium hover:bg-control-hover split:right-[calc(var(--source)+1.75rem)]`}
      >
        <Icon name="add" />
        {/* On a phone, the sign alone: the room is for the title. */}
        <span className={newButton === NEW ? 'max-split:hidden' : ''}>{newButton.text}</span>
      </button>
      {/* The room of the scroll bar is kept: its arrival would move every line of the answer. */}
      <div
        ref={thread}
        data-conversation-thread
        className={isEmpty ? 'mt-auto shrink-0' : 'min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]'}
      >
        <div className={`mx-auto max-w-180 px-4 pt-6 split:px-7 ${isEmpty ? 'pb-5' : 'pb-8'}`}>
          {scope && <div className="mb-6.5 text-sm text-pretty text-muted">{scope}</div>}
          {isEmpty && (
            <>
              <h2 className="text-center text-2xl leading-tight font-bold break-words text-balance split:text-[1.75rem]">
                {title}
              </h2>
              {lead !== undefined && (
                <p className="mx-auto mt-2.5 max-w-[46ch] text-center break-words whitespace-pre-line text-pretty text-muted">
                  {lead}
                </p>
              )}
            </>
          )}
          {children}
          <div ref={end} tabIndex={-1} className="outline-none" />
        </div>
      </div>
      {announcement !== undefined && (
        <p role="status" className="sr-only">
          {announcement}
        </p>
      )}
      <div className={`relative shrink-0 ${isEmpty ? 'mb-auto' : ''}`}>
        {away && (
          <button
            type="button"
            onClick={() => {
              toEnd()
              // This button leaves: the reading goes on from the end.
              end.current?.focus({ preventScroll: true })
            }}
            className={`${BUTTON} absolute bottom-full left-1/2 mb-2 -translate-x-1/2 border border-edge`}
          >
            <Icon name="down" />
            Revenir à la fin
          </button>
        )}
        {/* The same room as above, where no bar ever comes: the field stays under the text. */}
        <div className="flex">
          <div className="min-w-0 flex-1">
            <div className="mx-auto w-full max-w-180 px-4 pb-5 split:px-7">
              {attachments}
              <Composer
                {...composer}
                suggestions={isEmpty ? suggestions : undefined}
                conversation={conversation}
              />
              {footnote !== undefined && (
                <p className="mt-2 text-[0.8125rem] text-muted">{footnote}</p>
              )}
            </div>
          </div>
          {!isEmpty && <div className="shrink-0 overflow-hidden [scrollbar-gutter:stable]" />}
        </div>
      </div>
    </div>
  )
}

/** What the person asked, as the title of what follows. */
export function RequestTitle({ text }: { text: string }) {
  // A long text pasted as a question is not a title.
  const style =
    text.length > 200 ? 'font-medium' : 'text-[1.3125rem] leading-snug font-bold text-pretty'
  return <h2 className={`mb-3 break-words whitespace-pre-wrap ${style}`}>{text}</h2>
}
