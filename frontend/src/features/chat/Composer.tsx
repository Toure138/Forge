import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import type { ModelRef } from '../../lib/api'
import { useForgeNavigation } from '../../lib/forgeNavigation'
import { modelRefLabel } from '../../lib/models'
import { BAR_BUTTON, BAR_ICON, BUTTON, DARK_BUTTON, ROUND_BUTTON } from '../agents/styles'
import { asksForChart } from '../answer/asksForChart'
import { Icon } from '../layout/Icon'
import { AgentMentions } from './AgentMentions'
import { SuggestedQuestions } from './SuggestedQuestions'
import { type AgentChoice, ChatDraftContext, DraftMemoryContext } from './chatDraft'
import { useDictation } from './useDictation'
import { matching, mentionAt, mentionId, withoutMention } from './mention'
import type { Pickers } from './usePickers'

/** What the screen of an agent gives to its message field. */
export interface ComposerProps {
  canSend: boolean
  /** What the agent takes besides a text: its bases, a server; until the conversation starts. */
  add?: ReactNode
  /** « Joindre un fichier », before and after the start (spec 017). */
  attach?: ReactNode
  /** What was chosen there, in sight once « Outils » is closed. */
  chosen?: readonly string[]
  /** The agent answers nothing without a choice: « Outils » is open at first (FR-5). */
  needsChoice?: boolean
  /** The line of the model, until the conversation has its own. */
  modelChoice?: ReactNode
  /** Questions of the owner of the agent (spec 015), until the first message: untrusted text. */
  suggestions?: readonly string[]
  /** Each message may have other bases, another mode and another model (spec 040): nothing here is
   * fixed by the first one. */
  perMessage?: boolean
  /** A message that was sent from elsewhere and comes back (spec 040): what is typed stays. */
  givenBack?: { text: string } | null
  /** What the field expects, when it is not a message as usual. */
  placeholder?: string
  /** Over the field, from what is typed (spec 058). */
  above?: false | ((text: string) => ReactNode)
  /** Another number: the field takes the focus. */
  focusAsked?: number
  /** « Répondre avec un tableau » (spec 027, FR-14): for the agents that take it. */
  offersTable?: boolean
  /** Opens the data that may be taken (specs 051 and 052), before and after the start. */
  pickers?: Pickers
  /**
   * False when a spending limit refused the message: it goes back to the field (spec 013).
   * `asTable`: a table was asked for this question.
   */
  onSend: (text: string, options: { asTable: boolean }) => Promise<boolean>
}

interface Props extends ComposerProps {
  /** An answer is on its way: nothing can be sent. */
  isBusy: boolean
  /** Meanwhile, « Arrêter » takes the place of « Envoyer » (spec 025); none: its own button. */
  onStop?: () => void
  /** The model of the conversation; null until the server has started it. */
  model: ModelRef | null
  /** Another number: another conversation. What is typed stays. */
  conversation: number
}

/**
 * The message field (spec 016): a question, « Joindre », and « Outils » for all the rest, which
 * opens in the page and hides nothing. What was chosen stays in sight when it is closed (FR-4).
 */
export function Composer({
  canSend,
  add,
  attach,
  chosen = [],
  needsChoice = false,
  modelChoice,
  suggestions = [],
  perMessage = false,
  givenBack = null,
  placeholder = 'Votre message…',
  above = false,
  focusAsked = 0,
  offersTable = false,
  pickers: { onDrive, onPublicData, onCompanyData } = {},
  onSend,
  isBusy,
  onStop,
  model,
  conversation,
}: Props) {
  const draft = useContext(ChatDraftContext)
  const kept = useContext(DraftMemoryContext)
  const openApplications = useForgeNavigation()?.openApplications
  const memory = draft?.memory ?? kept
  const [input, setInput] = useState(() => memory?.text() ?? '')
  const [taken, setTaken] = useState(givenBack)
  if (taken !== givenBack) {
    setTaken(givenBack)
    if (givenBack !== null && input.trim() === '') setInput(givenBack.text)
  }
  const [caret, setCaret] = useState(0)
  /** For the next question of this conversation only. */
  const [tableFor, setTableFor] = useState<number | null>(null)
  const asTable = tableFor === conversation
  const setAsTable = (wanted: boolean) => setTableFor(wanted ? conversation : null)
  const [refusals, setRefusals] = useState(0)
  const field = useRef<HTMLTextAreaElement>(null)
  const toolsButton = useRef<HTMLButtonElement>(null)
  const stopHasFocus = useRef(false)
  const panelId = useId()
  const listId = useId()

  // « Outils »: what the person did, forgotten once the conversation starts, or another one.
  const started = model !== null && !perMessage
  const moment = `${conversation} ${started} ${needsChoice}`
  const [toggled, setToggled] = useState<{ moment: string; open: boolean } | null>(null)
  const wanted = toggled?.moment === moment ? toggled.open : needsChoice && !started
  // Back after a refusal: that is where the bases are changed.
  const isOpen = wanted && (started || !isBusy)
  const toggle = (open: boolean) => setToggled({ moment, open })
  const extra = started ? null : add
  const hasPanel =
    offersTable ||
    Boolean(extra) ||
    onPublicData !== undefined ||
    onDrive !== undefined ||
    onCompanyData !== undefined ||
    openApplications !== undefined

  useEffect(() => memory?.keepText(input), [memory, input])

  // Another agent was just chosen: the focus goes on from here.
  useEffect(() => {
    const arrival = memory?.takeArrival() ?? null
    if (arrival === null) return
    const button = arrival === 'add' ? toolsButton.current : null
    const target = button ?? field.current
    target?.focus()
  }, [memory])

  useEffect(() => {
    if (focusAsked > 0) field.current?.focus()
  }, [focusAsked])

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

  // Asked from the discussion: the button that asked is gone.
  const wasBusy = useRef(isBusy)
  useEffect(() => {
    const changed = wasBusy.current !== isBusy
    wasBusy.current = isBusy
    if (perMessage && changed && document.activeElement === document.body) field.current?.focus()
  }, [perMessage, isBusy])

  // At the end of what is typed, to be read again: nothing leaves by itself (spec 050, FR-9).
  const dictation = useDictation((heard) =>
    setInput((typed) => (typed.trim() === '' ? heard : `${typed.trimEnd()} ${heard}`)),
  )

  const submit = async (text: string) => {
    dictation?.drop()
    setInput('')
    setAsTable(false)
    if (perMessage) setToggled(null)
    // « Envoyer » leaves its place: on « Arrêter », a second press would stop at once.
    if (onStop !== undefined) field.current?.focus()
    // A chart is drawn from a table: asking for one asks for the other (spec 065).
    if (await onSend(text, { asTable: asTable || (offersTable && asksForChart(text)) })) return
    // Something else may have been typed meanwhile.
    setInput((typed) => (typed.trim() === '' ? text : `${text} ${typed}`))
    if (asTable) setAsTable(true)
    setRefusals((count) => count + 1)
  }

  const onSubmit = (e?: FormEvent) => {
    e?.preventDefault()
    const text = input.trim()
    if (!text || isBusy || !canSend) return
    void submit(text)
  }

  // « @ » (FR-8): the agents of the list only.
  const [closedAt, setClosedAt] = useState<number | null>(null)
  const [active, setActive] = useState(0)
  const mention = draft === null || isBusy ? null : mentionAt(input, caret)
  const found =
    draft === null || mention === null || mention.start === closedAt
      ? []
      : matching(draft.agents, mention.query)
  const activeIndex = Math.min(active, found.length - 1)

  const onWrite = (text: string, at: number) => {
    setInput(text)
    setCaret(at)
    setActive(0)
    if (mentionAt(text, at) === null) setClosedAt(null)
  }

  const chooseAgent = (agent: AgentChoice) => {
    if (draft === null || mention === null) return
    const rest = withoutMention(input, mention)
    onWrite(rest, mention.start)
    field.current?.focus()
    if (agent.key === draft.current) return
    // This field goes before its next effect.
    draft.memory.keepText(rest)
    draft.choose(agent.key, 'field')
  }

  /** Copied, never sent (spec 015, FR-19); what was typed besides stays. */
  const chooseQuestion = (question: string) => {
    const typed = input.trim()
    const replaces = typed === '' || suggestions.includes(typed)
    const text = replaces ? question : `${typed} ${question}`
    onWrite(text, text.length)
    field.current?.focus()
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // An accent or a word being composed: its « Entrée » is not ours.
    if (e.nativeEvent.isComposing) return
    if (found.length > 0 && mention !== null) {
      const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
      if (step !== undefined) {
        e.preventDefault()
        setActive((activeIndex + step + found.length) % found.length)
        return
      }
      if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey)) {
        e.preventDefault()
        chooseAgent(found[activeIndex])
        return
      }
      if (e.key === 'Escape') {
        e.stopPropagation()
        setClosedAt(mention.start)
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) onSubmit(e)
  }

  return (
    <form onSubmit={onSubmit} className="relative">
      {found.length > 0 && (
        <AgentMentions id={listId} agents={found} active={activeIndex} onChoose={chooseAgent} />
      )}
      {above !== false && !isBusy && above(input)}
      <div className="@container rounded-xl border border-edge bg-field has-[textarea:focus-visible]:outline-2 has-[textarea:focus-visible]:-outline-offset-1 has-[textarea:focus-visible]:outline-ink">
        <textarea
          ref={field}
          rows={1}
          className="field-sizing-content block max-h-[30dvh] scroll-mb-20 w-full resize-none overflow-y-auto bg-transparent px-4 pt-3.5 pb-2 outline-none"
          value={input}
          onChange={(e) => onWrite(e.target.value, e.target.selectionStart)}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          aria-label="Message"
          role={found.length > 0 ? 'combobox' : undefined}
          aria-autocomplete={found.length > 0 ? 'list' : undefined}
          aria-expanded={found.length > 0 ? true : undefined}
          aria-controls={found.length > 0 ? listId : undefined}
          aria-activedescendant={found.length > 0 ? mentionId(listId, activeIndex) : undefined}
        />
        <div className="flex flex-wrap items-center gap-1.5 px-2 pb-2">
          {attach}
          {hasPanel && (
            <button
              ref={toolsButton}
              type="button"
              aria-expanded={isOpen}
              aria-controls={isOpen ? panelId : undefined}
              onClick={() => toggle(!isOpen)}
              className={BAR_BUTTON}
            >
              <Icon name="models" className={BAR_ICON} />
              Outils
            </button>
          )}
          {/* On a phone, on its own line: the names of the buttons keep their room. */}
          <div className="order-first min-w-0 basis-full px-2 text-sm text-muted empty:hidden @lg:order-none @lg:flex-1 @lg:basis-0">
            {started && <p className="truncate">Modèle : {modelRefLabel(model)}</p>}
            {!isOpen && !started && chosen.map((one) => (
              <p key={one} className="line-clamp-2 wrap-anywhere">
                {one}
              </p>
            ))}
            {!isOpen && asTable && <p>Réponse avec un tableau</p>}
          </div>
          <div className="ml-auto flex items-center gap-1.5">
          {dictation !== null && (
            <button
              type="button"
              aria-label={dictation.isListening ? 'Arrêter la dictée' : 'Dicter'}
              title={dictation.isListening ? 'Arrêter la dictée' : 'Dicter'}
              onClick={() => {
                if (dictation.isListening) {
                  dictation.stop()
                  field.current?.focus()
                } else dictation.start()
              }}
              className={`${ROUND_BUTTON} ${dictation.isListening ? 'text-brand' : ''}`}
            >
              <Icon name={dictation.isListening ? 'stopped' : 'microphone'} />
            </button>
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
        {hasPanel && isOpen && (
          <div
            id={panelId}
            role="group"
            aria-label="Outils"
            onKeyDown={(e) => {
              if (e.key !== 'Escape') return
              e.stopPropagation()
              toggle(false)
              toolsButton.current?.focus()
            }}
            className="max-h-[40dvh] space-y-4 overflow-y-auto border-t border-line p-3"
          >
            <div className="flex flex-wrap gap-2 empty:hidden">
              {offersTable && (
                <button
                  type="button"
                  aria-pressed={asTable}
                  onClick={() => setAsTable(!asTable)}
                  className={`${BUTTON} border border-transparent aria-pressed:border-ink`}
                >
                  {asTable && <Icon name="check" />}
                  Répondre avec un tableau
                </button>
              )}
              {onDrive !== undefined && (
                <button type="button" onClick={onDrive} className={BUTTON}>
                  <Icon name="drive" />
                  Google Drive
                </button>
              )}
              {onCompanyData !== undefined && (
                <button type="button" onClick={onCompanyData} className={BUTTON}>
                  <Icon name="data" />
                  Données de l'entreprise
                </button>
              )}
              {onPublicData !== undefined && (
                <button type="button" onClick={onPublicData} className={BUTTON}>
                  <Icon name="web" />
                  Données publiques
                </button>
              )}
              {openApplications !== undefined && (
                <button type="button" onClick={openApplications} className={BUTTON}>
                  <Icon name="applications" />
                  Applications
                </button>
              )}
            </div>
            {extra}
          </div>
        )}
      </div>
      {dictation?.isRefused && (
        <p role="alert" className="mt-2 pl-1 text-sm text-danger">
          Le micro n'est pas accessible. Autorisez-le dans votre navigateur.
        </p>
      )}
      {!started && modelChoice && <div className="mt-2 pl-1">{modelChoice}</div>}
      {suggestions.length > 0 && (
        <SuggestedQuestions questions={suggestions} onChoose={chooseQuestion} />
      )}
    </form>
  )
}
