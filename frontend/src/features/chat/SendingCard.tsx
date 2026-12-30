import { type FormEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import type { MissionSending } from '../../lib/api'
import { PERSONAL_SOURCES, emailLines, eventLines } from '../../lib/personalSources'
import { BUTTON, DARK_BUTTON, FIELD } from '../agents/styles'
import { PersonalChoice } from '../workflows/PersonalChoice'
import { CallArguments, ToolName } from './ToolCalls'
import { useRefusalMessage } from './refusal'
import { useArrival } from './useArrival'
import type { AskedSending } from './useMission'

const MAX_WORDS = 300

type Kind = MissionSending['kind']
/** « Rien n'est parti »: of what leaves Forge; else, what is only read. */
const isRead = (kind: Kind) => kind === 'mail' || kind === 'calendar'

/** What became of it. `over`: nobody here knows whether an earlier answer was received. */
function toldOf(kind: Kind, answer: Exclude<AskedSending['answer'], 'waiting' | 'sending'>) {
  const nothing = isRead(kind) ? "rien n'a été lu" : "rien n'est parti"
  switch (answer) {
    case 'left':
      return 'Accord donné.'
    case 'kept':
      return `${nothing[0].toUpperCase()}${nothing.slice(1)}.`
    case 'unanswered':
      return `Sans réponse de votre part, ${nothing}.`
    case 'over':
      return "La mission n'attend plus votre réponse."
  }
}

export type OnAnswer = (
  sendingId: string,
  agreed: boolean,
  words: string | null,
  kept: number[] | null,
) => void

/**
 * What a Mission asks before something written from private documents leaves for the web (spec 037,
 * FR-7), before an external tool is called, or before my emails or my events are read (spec 044,
 * FR-4, FR-9), then what became of it, at the same place: the focus stays there.
 */
export function Sending({ asked, onAnswer }: { asked: AskedSending; onAnswer: OnAnswer }) {
  const { answer, sending } = asked
  const line = useRef<HTMLParagraphElement>(null)
  const hadFocus = useRef(false)
  const isOver = answer !== 'waiting' && answer !== 'sending'

  // The card had the focus, and is gone.
  useLayoutEffect(() => {
    if (isOver && hadFocus.current && document.activeElement === document.body) {
      line.current?.focus()
    }
  }, [isOver])

  return (
    <div onFocus={() => (hadFocus.current = true)} onBlur={() => (hadFocus.current = false)}>
      <p ref={line} role="status" tabIndex={-1} className="text-muted outline-none empty:hidden">
        {isOver && toldOf(sending.kind, answer)}
      </p>
      {!isOver && (
        <SendingCard
          key={sending.sending_id}
          sending={sending}
          asked={asked}
          onAnswer={onAnswer}
        />
      )}
    </div>
  )
}

interface CardProps {
  sending: MissionSending
  asked: AskedSending
  onAnswer: OnAnswer
}

function SendingCard(props: CardProps) {
  switch (props.sending.kind) {
    case 'search':
      return <SearchCard {...props} />
    case 'pages':
      return <PagesCard {...props} />
    case 'calls':
      return <CallsCard {...props} />
    default:
      return <PersonalCard {...props} />
  }
}

function SearchCard({ sending, ...card }: CardProps) {
  const fieldId = useId()
  const [proposed = ''] = sending.texts
  const [words, setWords] = useState(proposed)
  const [isEmpty, setEmpty] = useState(false)
  return (
    <Card
      {...card}
      sending={sending}
      title={'Envoyer cette recherche sur le web\u00a0?'}
      warning="Ces mots ont été écrits à partir de documents privés."
      yes="Envoyer"
      no="Ne pas envoyer"
      mistake={isEmpty ? 'Écrivez les mots à chercher.' : null}
      onAgree={(agree) => {
        if (words.trim() === '') setEmpty(true)
        else agree(words === proposed ? null : words.trim(), null)
      }}
    >
      <div className="space-y-1.5">
        <label htmlFor={fieldId} className="block text-sm font-medium">
          Mots envoyés
        </label>
        {/* Several lines to see, one to send. */}
        <textarea
          id={fieldId}
          value={words}
          rows={2}
          maxLength={MAX_WORDS}
          autoComplete="off"
          readOnly={card.asked.answer === 'sending'}
          aria-invalid={isEmpty}
          onChange={(e) => {
            setEmpty(false)
            setWords(e.target.value.replace(/\s*[\r\n]+\s*/g, ' '))
          }}
          className={FIELD}
        />
      </div>
    </Card>
  )
}

function PagesCard({ sending, ...card }: CardProps) {
  return (
    <Card
      {...card}
      sending={sending}
      title={'Ouvrir ces pages sur le web\u00a0?'}
      warning="Ces pages ont été choisies à partir de documents privés."
      yes="Ouvrir"
      no="Ne pas ouvrir"
      onAgree={(agree) => agree(null, null)}
    >
      <ul aria-label="Adresses" className="space-y-1">
        {sending.texts.map((address) => (
          <li key={address} dir="ltr" className="text-left break-all">
            {address}
          </li>
        ))}
      </ul>
    </Card>
  )
}

/** The lines agreed to, by their place; those of `off` are not, until ticked. */
function useKept(count: number, off: readonly number[] = []) {
  const [kept, setKept] = useState(() =>
    Array.from({ length: count }, (_, place) => !off.includes(place)),
  )
  const [isTold, setTold] = useState(false)
  const places = kept.flatMap((keep, place) => (keep ? [place] : []))
  return {
    kept,
    count: places.length,
    isTold,
    toggle: (place: number, keep: boolean) => {
      setTold(false)
      setKept((now) => now.with(place, keep))
    },
    /** All of them is said as such. */
    onAgree: (agree: Agree) => {
      if (places.length === 0) setTold(true)
      else agree(null, places.length === count ? null : places)
    },
  }
}

/** Before any model reads one of them (FR-4). Private events are left out until ticked. */
function PersonalCard({ sending, ...card }: CardProps) {
  const { kind, emails, events } = sending
  const words = PERSONAL_SOURCES[kind === 'mail' ? 'mail' : 'calendar']
  // Their place is what the answer names.
  const items = (kind === 'mail' ? emailLines(emails) : eventLines(events)).map((line, place) => ({
    ...line,
    id: String(place),
  }))
  const { kept, count, isTold, toggle, onAgree } = useKept(
    items.length,
    items.flatMap((line, place) => (line.proposed ? [] : [place])),
  )
  return (
    <Card
      {...card}
      sending={sending}
      title={words.approve}
      yes="Approuver"
      no="Refuser"
      mistake={isTold ? words.keepOne : null}
      onAgree={onAgree}
    >
      <fieldset disabled={card.asked.answer === 'sending'}>
        {/* The title of the card says it already. */}
        <legend className="sr-only">{words.found}</legend>
        <PersonalChoice
          items={items}
          isKept={({ id }) => kept[Number(id)]}
          onToggle={(id, keep) => toggle(Number(id), keep)}
        />
      </fieldset>
      <p role="status" className="text-sm text-muted">
        {count} sur {items.length} {words.kept}
      </p>
    </Card>
  )
}

/** Every argument is shown before anything leaves (FR-7); several calls, one agreement (FR-9). */
function CallsCard({ sending, ...card }: CardProps) {
  const { tool } = sending
  const calls = tool?.calls ?? []
  const { kept, count, isTold, toggle, onAgree } = useKept(calls.length)
  const id = useId()
  if (tool === null) return null
  const several = calls.length > 1
  return (
    <Card
      {...card}
      sending={sending}
      title={'Appeler cet outil externe\u00a0?'}
      warning={
        tool.kind === 'action'
          ? 'Cet outil peut agir hors de Forge.'
          : 'Ces paramètres ont été écrits à partir de sources privées.'
      }
      yes="Envoyer"
      no="Ne pas envoyer"
      mistake={isTold ? 'Gardez au moins un appel, ou refusez.' : null}
      onAgree={onAgree}
    >
      <ToolName tool={tool} />
      <fieldset disabled={card.asked.answer === 'sending'}>
        <legend className="sr-only">Appels</legend>
        <ul className="border-t border-line">
          {calls.map((args, place) => (
            <li key={place} className="space-y-2 border-b border-line py-3">
              {several && (
                <label className="flex w-fit items-center gap-3 font-semibold">
                  <input
                    type="checkbox"
                    checked={kept[place]}
                    aria-describedby={`${id}-${place}`}
                    onChange={(e) => toggle(place, e.target.checked)}
                  />
                  Appel {place + 1}
                </label>
              )}
              <div id={`${id}-${place}`}>
                <CallArguments args={args} />
              </div>
            </li>
          ))}
        </ul>
      </fieldset>
      {several && (
        <p role="status" className="text-sm text-muted">
          {count} sur {calls.length} appels gardés.
        </p>
      )}
    </Card>
  )
}

type Agree = (words: string | null, kept: number[] | null) => void

function Card({
  sending: { sending_id, kind, seconds },
  asked: { answer, error },
  onAnswer,
  title,
  warning,
  yes,
  no,
  mistake = null,
  onAgree,
  children,
}: CardProps & {
  title: string
  warning?: string
  yes: string
  no: string
  /** Why it cannot be agreed to as it is. */
  mistake?: string | null
  onAgree: (agree: Agree) => void
  children: ReactNode
}) {
  const titleId = useId()
  const refusalMessage = useRefusalMessage()
  const heading = useArrival<HTMLHeadingElement>()
  const isBusy = answer === 'sending'
  const minutes = Math.floor(seconds / 60)
  const nothing = isRead(kind) ? "rien n'est lu" : 'rien ne part'

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!isBusy) onAgree((words, kept) => onAnswer(sending_id, true, words, kept))
  }

  return (
    <section aria-labelledby={titleId} className="rounded-lg border border-edge p-4 split:p-5">
      <form noValidate onSubmit={onSubmit} className="space-y-3">
        <h3
          id={titleId}
          ref={heading}
          tabIndex={-1}
          className="scroll-my-10 font-semibold outline-none"
        >
          {title}
        </h3>
        {warning !== undefined && <p className="text-sm text-pretty text-warn">{warning}</p>}
        {children}
        {(mistake !== null || error !== null) && (
          <p role="alert" className="text-sm text-danger">
            {mistake ?? (error !== null && refusalMessage(error))}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" aria-disabled={isBusy} className={DARK_BUTTON}>
            {yes}
          </button>
          <button
            type="button"
            aria-disabled={isBusy}
            onClick={() => !isBusy && onAnswer(sending_id, false, null, null)}
            className={BUTTON}
          >
            {no}
          </button>
          <p className="text-sm text-muted">
            {minutes >= 1
              ? `Sans réponse sous ${minutes} min, ${nothing}.`
              : `Sans réponse, ${nothing}.`}
          </p>
        </div>
      </form>
    </section>
  )
}
