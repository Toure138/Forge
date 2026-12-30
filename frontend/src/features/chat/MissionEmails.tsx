import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { EmailBatch, PreparedEmail } from '../../lib/api'
import {
  ASIDE_LABELS,
  BATCH_REASON_LABELS,
  FLAG_LABELS,
  STATE_LABELS,
  isBlocked,
  messages,
  outcome,
  preventing,
} from '../../lib/emails'
import { messageFor } from '../../lib/errors'
import { formatDeadline } from '../../lib/format'
import { AUTHORIZATIONS } from '../../lib/personalSources'
import { BUTTON, DANGER_BUTTON, DARK_BUTTON, FIELD, FIELD_LABEL } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { useGoogleAuthorization } from '../workflows/useGoogleAuthorization'
import { type MissionEmails as Emails, useMissionEmails } from './useMissionEmails'

/**
 * The emails that a Mission prepared, under its result and in the history (spec 041, FR-8 to
 * FR-14, FR-23): every recipient and every text can be read, corrected or taken out, then ONE click
 * sends them. What a model, a table or a document wrote is shown as plain text. Nothing without any.
 */
export function MissionEmails({ orgId, missionId }: { orgId: string; missionId: string }) {
  const emails = useMissionEmails(orgId, missionId)
  const { batch, error } = emails
  if (batch === null) return null
  if (batch === undefined) {
    return error === null ? null : (
      <div className="space-y-2">
        <p role="alert" className="text-pretty text-danger">
          {error}
        </p>
        <button type="button" onClick={() => void emails.reload()} className={BUTTON}>
          Réessayer
        </button>
      </div>
    )
  }
  return <Card batch={batch} emails={emails} />
}

function title(batch: EmailBatch, isSending: boolean): string {
  const waiting = batch.emails.filter(({ state }) => state === 'ready').length
  if (batch.status === 'draft') return `${messages(waiting)} à envoyer`
  if (batch.status === 'expired') return 'Messages non envoyés'
  if (batch.status === 'sending') return isSending ? 'Envoi en cours' : 'Envoi interrompu'
  return batch.status === 'finished' ? 'Envoi terminé' : 'Envoi arrêté'
}

function Card({ batch, emails }: { batch: EmailBatch; emails: Emails }) {
  const { error, isBusy, isSending } = emails
  const titleId = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const [opened, setOpened] = useState<ReadonlySet<number>>(() => new Set([1]))
  const [corrected, setCorrected] = useState<number | null>(null)
  const isDraft = batch.status === 'draft'
  const shown = batch.emails.filter(({ state }) => state !== 'removed')
  const readable = shown.filter(({ to }) => to !== null)
  const allOpen = readable.length > 0 && readable.every(({ n }) => opened.has(n))
  const over = batch.emails.filter(
    ({ state }) => state !== 'ready' && state !== 'sending' && state !== 'removed',
  ).length

  const toggle = (n: number) =>
    setOpened((before) => {
      const next = new Set(before)
      if (!next.delete(n)) next.add(n)
      return next
    })
  /** The button that was pressed goes away: the focus stays in the card. */
  const toHeading = () => heading.current?.focus()

  return (
    <section
      aria-labelledby={titleId}
      className="space-y-4 rounded-lg border border-edge p-4 leading-normal split:p-5"
    >
      <div>
        <h4
          id={titleId}
          ref={heading}
          tabIndex={-1}
          className="scroll-my-10 text-lg font-bold outline-none"
        >
          {title(batch, isSending)}
        </h4>
        {isDraft && (
          <p className="text-sm text-muted">Valables jusqu'à {formatDeadline(batch.expires_at)}</p>
        )}
        {batch.sender !== null && (isDraft || batch.status === 'sending') && (
          <p className="text-sm break-all">Depuis {batch.sender}</p>
        )}
      </div>

      <Following batch={batch} over={over} total={shown.length} />
      {batch.reason !== null && (
        <p className="text-pretty text-warn">{BATCH_REASON_LABELS[batch.reason]}</p>
      )}
      {batch.status === 'expired' && (
        <p className="text-pretty text-warn">{BATCH_REASON_LABELS.expired}</p>
      )}

      {readable.length > 1 && (
        <button
          type="button"
          onClick={() => setOpened(new Set(allOpen ? [] : readable.map(({ n }) => n)))}
          className={BUTTON}
        >
          {allOpen ? 'Tout replier' : 'Tout afficher'}
        </button>
      )}
      <ol aria-label="Messages" className="space-y-2">
        {shown.map((email) => (
          <Message
            key={email.n}
            email={email}
            isDraft={isDraft}
            isOpen={opened.has(email.n)}
            onToggle={() => toggle(email.n)}
            isCorrected={corrected === email.n}
            onCorrect={(on) => setCorrected(on ? email.n : null)}
            emails={emails}
            onRemoved={toHeading}
          />
        ))}
      </ol>
      <Aside batch={batch} />

      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {error}
        </p>
      )}
      {isDraft && (
        <Confirm batch={batch} emails={emails} editing={corrected !== null} onSent={toHeading} />
      )}
      {batch.status === 'sending' && (
        <div className="flex flex-wrap gap-2">
          {!isSending && (
            <button
              type="button"
              onClick={() => {
                emails.resume()
                toHeading()
              }}
              className={DARK_BUTTON}
            >
              Continuer
            </button>
          )}
          <button
            type="button"
            aria-disabled={isBusy}
            onClick={() => void emails.stop().then((stopped) => stopped && toHeading())}
            className={DANGER_BUTTON}
          >
            Arrêter
          </button>
        </div>
      )}
    </section>
  )
}

/** Announced as it goes on. */
function Following({ batch, over, total }: { batch: EmailBatch; over: number; total: number }) {
  const told =
    batch.status === 'sending'
      ? `${over} sur ${total}`
      : batch.status === 'finished' || batch.status === 'stopped'
        ? outcome(batch)
        : ''
  return (
    <div role="status" className="space-y-2 empty:hidden">
      {told !== '' && <p className="font-semibold">{told}</p>}
      {batch.status === 'sending' && (
        <progress aria-label="Messages traités" value={over} max={total} className="w-full" />
      )}
    </div>
  )
}

function Message({ email, isDraft, isOpen, onToggle, isCorrected, onCorrect, emails, onRemoved }: {
  email: PreparedEmail
  isDraft: boolean
  isOpen: boolean
  onToggle: () => void
  isCorrected: boolean
  onCorrect: (on: boolean) => void
  emails: Emails
  onRemoved: () => void
}) {
  const { n, state, to, subject, text, flags } = email
  const correct = useRef<HTMLButtonElement>(null)
  const wasCorrected = useRef(false)
  useEffect(() => {
    if (wasCorrected.current && !isCorrected) correct.current?.focus()
    wasCorrected.current = isCorrected
  }, [isCorrected])
  const name = to ?? `Message ${n}`
  const status = <span className="shrink-0 text-sm text-muted">{STATE_LABELS[state]}</span>
  const warnings = flags.length > 0 && (
    <ul
      aria-label={`À vérifier : ${name}`}
      className={`space-y-1 px-4 pb-3 text-sm ${isBlocked(email) ? 'text-danger' : 'text-warn'}`}
    >
      {flags.map((flag) => (
        <li key={flag}>{FLAG_LABELS[flag]}</li>
      ))}
    </ul>
  )
  if (to === null) {
    return (
      <li className="flex min-h-11 items-center justify-between gap-3 rounded-lg border border-line px-4 py-2">
        <span>{name}</span>
        {status}
      </li>
    )
  }
  return (
    <li className="rounded-lg border border-line">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={onToggle}
        className="flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-4 py-2 text-left hover:bg-control"
      >
        <span className="min-w-0 flex-1">
          <span className="block font-semibold break-all">{to}</span>
          <span className="block wrap-anywhere text-sm">{subject}</span>
        </span>
        {!isDraft && status}
        <Icon name="down" className={`size-4 shrink-0 ${isOpen ? 'rotate-180' : ''}`} />
      </button>
      {warnings}
      {isOpen && isCorrected && (
        <Correction email={email} emails={emails} onDone={() => onCorrect(false)} />
      )}
      {isOpen && !isCorrected && (
        <div className="space-y-3 border-t border-line px-4 py-3">
          <p className="wrap-anywhere whitespace-pre-wrap">{text}</p>
          {isDraft && (
            <div className="flex flex-wrap gap-2">
              <button
                ref={correct}
                type="button"
                aria-label={`Corriger le message à ${to}`}
                onClick={() => onCorrect(true)}
                className={BUTTON}
              >
                Corriger
              </button>
              <button
                type="button"
                aria-label={`Retirer le message à ${to}`}
                aria-disabled={emails.isBusy}
                onClick={() => void emails.remove(n).then((removed) => removed && onRemoved())}
                className={DANGER_BUTTON}
              >
                Retirer
              </button>
            </div>
          )}
        </div>
      )}
    </li>
  )
}

function Correction({ email, emails, onDone }: {
  email: PreparedEmail
  emails: Emails
  onDone: () => void
}) {
  const [to, setTo] = useState(email.to ?? '')
  const [subject, setSubject] = useState(email.subject ?? '')
  const [text, setText] = useState(email.text ?? '')
  const first = useRef<HTMLInputElement>(null)
  const id = useId()
  useEffect(() => first.current?.focus(), [])
  const save = async (event: FormEvent) => {
    event.preventDefault()
    if (await emails.correct(email.n, { to, subject, text })) onDone()
  }
  return (
    <form
      noValidate
      aria-label={`Corriger le message à ${email.to}`}
      onSubmit={(event) => void save(event)}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        event.stopPropagation()
        onDone()
      }}
      className="space-y-3 border-t border-line px-4 py-3"
    >
      <div>
        <label htmlFor={`${id}-to`} className={FIELD_LABEL}>
          Destinataire
        </label>
        <input
          ref={first}
          id={`${id}-to`}
          type="text"
          inputMode="email"
          autoComplete="off"
          spellCheck={false}
          maxLength={320}
          value={to}
          onChange={(event) => setTo(event.target.value)}
          className={FIELD}
        />
      </div>
      <div>
        <label htmlFor={`${id}-subject`} className={FIELD_LABEL}>
          Objet
        </label>
        <input
          id={`${id}-subject`}
          maxLength={250}
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
          className={FIELD}
        />
      </div>
      <div>
        <label htmlFor={`${id}-text`} className={FIELD_LABEL}>
          Texte
        </label>
        <textarea
          id={`${id}-text`}
          rows={8}
          maxLength={6000}
          value={text}
          onChange={(event) => setText(event.target.value)}
          className={FIELD}
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" aria-disabled={emails.isBusy} className={DARK_BUTTON}>
          Enregistrer
        </button>
        <button type="button" onClick={onDone} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}

/** Whom Forge does not write to, and why. */
function Aside({ batch: { aside, set_aside } }: { batch: EmailBatch }) {
  const titleId = useId()
  if (set_aside === 0) return null
  return (
    <div className="text-warn">
      <h5 id={titleId} className="font-semibold">
        Mis de côté : {set_aside}
      </h5>
      {aside.length > 0 && (
        <ul aria-labelledby={titleId} className="mt-1 list-disc space-y-1 pl-5">
          {aside.map(({ named, reason }, place) => (
            <li key={place} className="wrap-anywhere">
              {named} : {ASIDE_LABELS[reason]}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Confirm({ batch, emails, editing, onSent }: {
  batch: EmailBatch
  emails: Emails
  /** A correction that is not saved would not leave. */
  editing: boolean
  onSent: () => void
}) {
  const [copyToMe, setCopyToMe] = useState(batch.copy_to_me)
  const reasonId = useId()
  const waiting = batch.emails.filter(({ state }) => state === 'ready').length
  const code = preventing(batch)
  if (batch.allowed && batch.sender === null) return <Authorize onGiven={emails.reload} />
  const reason = editing
    ? 'Enregistrez ou annulez votre correction avant d’envoyer.'
    : code === null
      ? null
      : messageFor(code)
  const isOff = reason !== null || emails.isBusy
  return (
    <div className="space-y-3">
      {reason !== null && (
        <p id={reasonId} className="text-pretty text-warn">
          {reason}
        </p>
      )}
      <label className="flex min-h-11 items-center gap-2">
        <input
          type="checkbox"
          checked={copyToMe}
          onChange={(event) => setCopyToMe(event.target.checked)}
          className="size-4"
        />
        Copie à moi
      </label>
      <button
        type="button"
        aria-disabled={isOff}
        aria-describedby={reason !== null ? reasonId : undefined}
        onClick={() => {
          if (!isOff) void emails.confirm(copyToMe).then((confirmed) => confirmed && onSent())
        }}
        className={`${DARK_BUTTON} aria-disabled:cursor-default aria-disabled:bg-control aria-disabled:text-muted`}
      >
        Envoyer {messages(waiting)}
      </button>
    </div>
  )
}

/** Without the authorization to send: given in a window apart, so that nothing here is lost. */
function Authorize({ onGiven }: { onGiven: () => unknown }) {
  const { state, start } = useGoogleAuthorization('mail_sending', () => void onGiven())
  const waiting = state.status === 'waiting' || state.status === 'starting'
  return (
    <div className="space-y-2">
      <button
        type="button"
        aria-disabled={waiting}
        onClick={() => !waiting && void start()}
        className={`${DARK_BUTTON} aria-disabled:cursor-default aria-disabled:bg-control aria-disabled:text-muted`}
      >
        {AUTHORIZATIONS.mail_sending.authorize}
      </button>
      {state.status === 'waiting' && (
        <p role="status">
          Autorisation en attente.{' '}
          {state.blocked && (
            <a
              href={AUTHORIZATIONS.mail_sending.authorizeUrl}
              target="_blank"
              rel="noreferrer"
              className="underline"
            >
              Ouvrir Google
            </a>
          )}
        </p>
      )}
      {state.status === 'expired' && (
        <p role="alert" className="text-danger">
          L'autorisation a expiré.
        </p>
      )}
      {state.status === 'failed' && (
        <p role="alert" className="text-danger">
          {messageFor(state.code)}
        </p>
      )}
    </div>
  )
}
