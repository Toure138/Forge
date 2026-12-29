import { type DragEvent, type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import type { ModelRef } from '../../lib/api'
import { modelRefLabel } from '../../lib/models'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import type { FollowEnd } from './useFollowEnd'

/** What the screen of an agent says around its conversation. */
export interface FrameProps {
  /** The title of an empty conversation, then a few words about the agent (plain text). */
  title: string
  lead?: string
  /** The choices of a new conversation, until the server has started it. */
  setup: ReactNode
  /** What the conversation covers, at its top. */
  scope?: ReactNode
  /** Under the message field. */
  footnote?: string
  canSend: boolean
  /** « Répondre avec un tableau » (spec 027, FR-14): for the agents that take it. */
  offersTable?: boolean
  /**
   * False when a spending limit refused the message: it goes back to the field (spec 013).
   * `asTable`: a table was asked for this question.
   */
  onSend: (text: string, options: { asTable: boolean }) => Promise<boolean>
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
  /** Meanwhile, « Arrêter » takes the place of « Envoyer » (spec 025); none: its own button. */
  onStop?: () => void
  /** Where the answer and its steps are, for a screen reader: never its text. */
  announcement?: string
  /** The model of the conversation; null until the server has started it. */
  model: ModelRef | null
  follow: FollowEnd
  /** The exchanges. */
  children: ReactNode
}

/** The place of a conversation, « Nouveau » and the message field, whatever the agent. */
export function ConversationFrame({
  title,
  lead,
  setup,
  scope,
  footnote,
  canSend,
  offersTable = false,
  onSend,
  onNew,
  attachments,
  onDropFiles,
  isEmpty,
  isBusy,
  onStop,
  announcement,
  model,
  follow: { thread, away, toEnd },
  children,
}: Props) {
  const [input, setInput] = useState('')
  /** For the next question only. */
  const [asTable, setAsTable] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const [refusals, setRefusals] = useState(0)
  const end = useRef<HTMLDivElement>(null)
  const stopHasFocus = useRef(false)
  const [isOver, setIsOver] = useState(false)

  // What had the focus may have gone with the refused exchange.
  useEffect(() => {
    if (refusals > 0 && document.activeElement === document.body) field.current?.focus()
  }, [refusals])

  // The answer has ended: « Arrêter » is gone, with its focus.
  useEffect(() => {
    if (isBusy || !stopHasFocus.current) return
    stopHasFocus.current = false
    field.current?.focus()
  }, [isBusy])

  const submit = async (text: string) => {
    setInput('')
    setAsTable(false)
    // « Envoyer » leaves its place: on « Arrêter », a second press would stop at once.
    if (onStop !== undefined) field.current?.focus()
    if (await onSend(text, { asTable })) return
    // Something else may have been typed meanwhile.
    setInput((typed) => (typed.trim() === '' ? text : `${text} ${typed}`))
    if (asTable) setAsTable(true)
    setRefusals((count) => count + 1)
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const text = input.trim()
    if (!text || isBusy || !canSend) return
    void submit(text)
  }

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
      className={`mr-(--source) flex min-h-0 flex-1 flex-col ${isOver ? 'outline-2 -outline-offset-2 outline-ink outline-dashed' : ''}`}
    >
      <button
        type="button"
        onClick={() => {
          setAsTable(false)
          onNew()
        }}
        className="absolute top-4 right-[calc(var(--source)+1rem)] inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full bg-control px-4 text-[0.9375rem] font-medium hover:bg-control-hover split:right-[calc(var(--source)+1.75rem)]"
      >
        <Icon name="add" />
        Nouveau
      </button>
      {/* The room of the scroll bar is kept: its arrival would move every line of the answer. */}
      <div ref={thread} data-conversation-thread className="min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div className="mx-auto max-w-180 px-4 pt-6 pb-8 split:px-7">
          {scope && <div className="mb-6.5 text-sm text-pretty text-muted">{scope}</div>}
          {isEmpty && (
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
          {children}
          <div ref={end} tabIndex={-1} className="outline-none" />
        </div>
      </div>
      {announcement !== undefined && (
        <p role="status" className="sr-only">
          {announcement}
        </p>
      )}
      <div className="relative shrink-0">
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
        <div className="overflow-hidden [scrollbar-gutter:stable]">
          {attachments && <div className="mx-auto w-full max-w-180 px-4 split:px-7">{attachments}</div>}
          <form onSubmit={onSubmit} className="mx-auto w-full max-w-180 px-4 pb-5 split:px-7">
            <div className="@container rounded-lg border border-edge bg-field has-[input:focus-visible]:outline-2 has-[input:focus-visible]:-outline-offset-1 has-[input:focus-visible]:outline-ink">
              <input
                ref={field}
                className="w-full bg-transparent px-4 pt-3.5 pb-2 outline-none"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Votre message…"
                aria-label="Message"
              />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pr-2 pb-2 pl-4">
                <div className="min-w-0 flex-1 text-sm text-muted">
                  {model !== null && <p className="truncate">Modèle : {modelRefLabel(model)}</p>}
                </div>
                {offersTable && (
                  // Without enough room for the three, on its own line, above the two others.
                  <div className="@max-lg:order-first @max-lg:-ml-2 @max-lg:basis-full">
                    <button
                      type="button"
                      aria-pressed={asTable}
                      onClick={() => setAsTable(!asTable)}
                      className={`${BUTTON} border border-transparent aria-pressed:border-ink`}
                    >
                      {asTable && <Icon name="check" />}
                      Répondre avec un tableau
                    </button>
                  </div>
                )}
                {isBusy && onStop !== undefined ? (
                  <button
                    key="stop"
                    type="button"
                    onFocus={() => (stopHasFocus.current = true)}
                    onBlur={() => (stopHasFocus.current = false)}
                    onClick={onStop}
                    className={DARK_BUTTON}
                  >
                    Arrêter
                  </button>
                ) : (
                  <button
                    key="send"
                    type="submit"
                    disabled={isBusy || !input.trim() || !canSend}
                    className="min-h-11 shrink-0 cursor-pointer rounded-full bg-brand px-4 text-[0.9375rem] font-semibold text-on-brand hover:bg-brand-hover disabled:cursor-default disabled:bg-control disabled:text-muted"
                  >
                    Envoyer
                  </button>
                )}
              </div>
            </div>
            {footnote !== undefined && <p className="mt-2 text-[0.8125rem] text-muted">{footnote}</p>}
          </form>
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
