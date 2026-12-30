import { type FormEvent, useId, useLayoutEffect, useRef, useState } from 'react'
import type { MissionSending } from '../../lib/api'
import { BUTTON, DARK_BUTTON, FIELD } from '../agents/styles'
import { useRefusalMessage } from './refusal'
import { useArrival } from './useArrival'
import type { AskedSending } from './useMission'

const MAX_WORDS = 300

/** What became of it. `over`: nobody here knows whether an earlier answer was received. */
const TOLD: Readonly<Record<Exclude<AskedSending['answer'], 'waiting' | 'sending'>, string>> = {
  left: 'Accord donné.',
  kept: "Rien n'est parti.",
  unanswered: "Sans réponse de votre part, rien n'est parti.",
  over: "La mission n'attend plus votre réponse.",
}

type OnAnswer = (sendingId: string, agreed: boolean, words: string | null) => void

/**
 * What a Mission asks before something written from private documents leaves for the web (spec 037,
 * FR-7), then what became of it, at the same place: the focus stays there.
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
        {isOver && TOLD[answer]}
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

function SendingCard({
  sending: { sending_id, kind, texts, seconds },
  asked: { answer, error },
  onAnswer,
}: {
  sending: MissionSending
  asked: AskedSending
  onAnswer: OnAnswer
}) {
  const titleId = useId()
  const fieldId = useId()
  const refusalMessage = useRefusalMessage()
  const title = useArrival<HTMLHeadingElement>()
  const [proposed = ''] = texts
  const [words, setWords] = useState(proposed)
  const [isEmpty, setEmpty] = useState(false)
  const isSearch = kind === 'search'
  const isBusy = answer === 'sending'
  const minutes = Math.floor(seconds / 60)

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (isBusy) return
    if (isSearch && words.trim() === '') {
      setEmpty(true)
      return
    }
    const isCorrected = isSearch && words !== proposed
    onAnswer(sending_id, true, isCorrected ? words.trim() : null)
  }

  return (
    <section aria-labelledby={titleId} className="rounded-lg border border-edge p-4 split:p-5">
      <form noValidate onSubmit={onSubmit} className="space-y-3">
        <h3
          id={titleId}
          ref={title}
          tabIndex={-1}
          className="scroll-my-10 font-semibold outline-none"
        >
          {isSearch ? 'Envoyer cette recherche sur le web\u00a0?' : 'Ouvrir ces pages sur le web\u00a0?'}
        </h3>
        <p className="text-sm text-pretty text-warn">
          {isSearch
            ? 'Ces mots ont été écrits à partir de documents privés.'
            : 'Ces pages ont été choisies à partir de documents privés.'}
        </p>
        {isSearch ? (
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
              readOnly={isBusy}
              aria-invalid={isEmpty}
              onChange={(e) => {
                setEmpty(false)
                setWords(e.target.value.replace(/\s*[\r\n]+\s*/g, ' '))
              }}
              className={FIELD}
            />
          </div>
        ) : (
          <ul aria-label="Adresses" className="space-y-1">
            {texts.map((address) => (
              <li key={address} dir="ltr" className="text-left break-all">
                {address}
              </li>
            ))}
          </ul>
        )}
        {(isEmpty || error !== null) && (
          <p role="alert" className="text-sm text-danger">
            {isEmpty ? 'Écrivez les mots à chercher.' : error !== null && refusalMessage(error)}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button type="submit" aria-disabled={isBusy} className={DARK_BUTTON}>
            {isSearch ? 'Envoyer' : 'Ouvrir'}
          </button>
          <button
            type="button"
            aria-disabled={isBusy}
            onClick={() => !isBusy && onAnswer(sending_id, false, null)}
            className={BUTTON}
          >
            {isSearch ? 'Ne pas envoyer' : 'Ne pas ouvrir'}
          </button>
          <p className="text-sm text-muted">
            {minutes >= 1
              ? `Sans réponse sous ${minutes} min, rien ne part.`
              : 'Sans réponse, rien ne part.'}
          </p>
        </div>
      </form>
    </section>
  )
}
