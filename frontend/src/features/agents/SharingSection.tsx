import { type FormEvent, useId, useRef, useState } from 'react'
import type { ConfiguredAgentShare } from '../../lib/api'
import type { Sharing } from '../../lib/agents'
import { ConfirmBox } from './ConfirmBox'
import { BUTTON, FIELD, FIELD_LABEL } from './styles'
import { codeOf } from './useConfiguredAgents'

/** The requests of what is shared; each throws the refusal of the server. */
export interface SharingCalls {
  /** With the whole organization, or no longer: what changed. */
  setEveryone: (shared: boolean) => Promise<Partial<Sharing>>
  add: (email: string) => Promise<ConfiguredAgentShare>
  remove: (userId: string) => Promise<void>
}

export interface SharingWords {
  /** What sharing does not give. */
  reminder: string
  /** Under « Toute l'organisation ». */
  guests: string
  /** Once it is done. `others`: people added by name keep their access. */
  everyone: (shared: boolean, others: boolean) => string
  added: (name: string) => string
  /** `everyone`: the organization still has access, this person perhaps with it. */
  removed: (name: string, everyone: boolean) => string
  /**
   * What taking an access away may do, asked first; without it, it is done at once. `rest`: the
   * other kind of sharing goes on.
   */
  warning?: (from: 'everyone' | 'person', rest: boolean) => string
  /** What is asked before any access is given (spec 039, FR-13); without it, it is given at once. */
  precaution?: { title: string; text: string; confirm: string; cancel: string }
  refusal: (code: string) => string
}

interface Props {
  /** Of something of mine; the names and addresses are plain text. */
  sharing: Sharing
  calls: SharingCalls
  words: SharingWords
  /** What changed, once the server has accepted it. */
  onChange: (sharing: Partial<Sharing>) => void
}

/**
 * What is asked before it is taken away: the organization, or a person (their id); or before it is
 * given (`opening`).
 */
type Question =
  | { from: 'everyone' }
  | { from: 'person'; userId: string }
  | { from: 'opening'; to: Feedback['about'] }

/** What is said of the last change, beside what made it: one answer at a time. */
interface Feedback {
  about: 'everyone' | 'people'
  ok: boolean
  text: string
}

/**
 * Who may use an agent (spec 009, FR-6 to FR-8) or a workflow (spec 020, FR-1 to FR-3): the whole
 * organization without its Guests, and people added by address; one does not change the other. Each
 * change acts at once, unlike the fields of the form. The answer is the same for an unknown person
 * and for one of another organization: nothing here tells them apart.
 */
export function SharingSection({ sharing, calls, words, onChange }: Props) {
  const { shared_with_organization: withEveryone, shares } = sharing
  const [email, setEmail] = useState('')
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const [question, setQuestion] = useState<Question | null>(null)
  const addressRef = useRef<HTMLInputElement>(null)
  const id = useId()

  /** One change at a time; a second click meanwhile is ignored, and keeps the focus where it is. */
  const run = async (about: Feedback['about'], action: () => Promise<string>) => {
    if (busy) return
    setBusy(true)
    setFeedback(null)
    try {
      setFeedback({ about, ok: true, text: await action() })
    } catch (error) {
      setFeedback({ about, ok: false, text: words.refusal(codeOf(error)) })
    } finally {
      setBusy(false)
    }
  }

  const shareWithEveryone = (shared: boolean) =>
    run('everyone', async () => {
      onChange(await calls.setEveryone(shared))
      return words.everyone(shared, shares.length > 0)
    })

  const add = () =>
    run('people', async () => {
      const share = await calls.add(email.trim())
      onChange({ shares: [...shares, share] })
      setEmail('')
      return words.added(share.name)
    })
  const onAdd = (e: FormEvent) => {
    e.preventDefault()
    if (email.trim() === '') return
    if (words.precaution) setQuestion({ from: 'opening', to: 'people' })
    else void add()
  }

  const remove = (share: ConfiguredAgentShare) =>
    run('people', async () => {
      try {
        await calls.remove(share.user_id)
      } catch (error) {
        if (codeOf(error) !== 'share_not_found') throw error // already done elsewhere
      }
      onChange({ shares: shares.filter((s) => s.user_id !== share.user_id) })
      addressRef.current?.focus() // the button goes away with the person
      return words.removed(share.name, withEveryone)
    })

  /** What is confirmed closes its question first: the focus goes back to what asked it. */
  const confirm = (action: Promise<void>) => {
    setQuestion(null)
    void action
  }

  const answerTo = (about: Feedback['about']) =>
    feedback?.about === about && (
      <p
        id={`${id}-feedback`}
        role={feedback.ok ? 'status' : 'alert'}
        className={`mt-2 text-sm text-pretty wrap-anywhere ${feedback.ok ? 'text-muted' : 'text-danger'}`}
      >
        {feedback.text}
      </p>
    )
  const precaution = (to: Feedback['about'], open: () => Promise<void>) =>
    question?.from === 'opening' &&
    question.to === to &&
    words.precaution && (
      <ConfirmBox
        title={words.precaution.title}
        confirmLabel={words.precaution.confirm}
        cancelLabel={words.precaution.cancel}
        busy={busy}
        onConfirm={() => confirm(open())}
        onCancel={() => setQuestion(null)}
      >
        {words.precaution.text}
      </ConfirmBox>
    )
  const describedBy = (about: Feedback['about']) =>
    feedback?.about === about ? `${id}-feedback` : undefined

  return (
    <div className="space-y-6.5">
      <p className="rounded-lg bg-control px-4 py-3.5">
        {words.reminder}
      </p>
      <div className="space-y-3">
        <label className="flex cursor-pointer items-center gap-3">
          <input
            type="checkbox"
            checked={withEveryone}
            aria-describedby={describedBy('everyone')}
            onChange={(e) => {
              if (withEveryone && words.warning) setQuestion({ from: 'everyone' })
              else if (!withEveryone && words.precaution) {
                setQuestion({ from: 'opening', to: 'everyone' })
              }
              else void shareWithEveryone(e.target.checked)
            }}
            className="size-5 shrink-0 accent-brand"
          />
          <span>
            <span className="block font-medium">Toute l'organisation</span>{' '}
            <span className="block text-sm text-muted">{words.guests}</span>
          </span>
        </label>
        {answerTo('everyone')}
        {precaution('everyone', () => shareWithEveryone(true))}
        {question?.from === 'everyone' && (
          <ConfirmBox
            title="Ne plus partager avec toute l'organisation ?"
            confirmLabel="Ne plus partager"
            cancelLabel="Garder"
            busy={busy}
            onConfirm={() => confirm(shareWithEveryone(false))}
            onCancel={() => setQuestion(null)}
          >
            {words.warning?.('everyone', shares.length > 0)}
          </ConfirmBox>
        )}
      </div>
      <form noValidate onSubmit={onAdd}>
        <label htmlFor={`${id}-address`} className={FIELD_LABEL}>
          Ajouter une personne
        </label>
        <div className="flex gap-2">
          <input
            ref={addressRef}
            id={`${id}-address`}
            type="text"
            inputMode="email"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={320}
            placeholder="Son adresse email"
            value={email}
            aria-describedby={describedBy('people')}
            onChange={(e) => {
              setEmail(e.target.value)
              setFeedback(null)
            }}
            className={FIELD}
          />
          <button type="submit" className={BUTTON}>
            Ajouter
          </button>
        </div>
        {answerTo('people')}
      </form>
      {precaution('people', add)}
      {shares.length === 0 ? (
        <p className="text-muted">Aucune personne ajoutée.</p>
      ) : (
        <ul aria-label="Personnes ajoutées">
          {shares.map((share) => (
            <li key={share.user_id} className="space-y-2 border-b border-line py-2">
              <div className="flex min-h-11.5 items-center justify-between gap-3">
                <span className="min-w-0">
                  <span className="block font-medium wrap-anywhere">{share.name}</span>
                  <span className="block truncate text-sm text-muted">{share.email}</span>
                </span>
                <button
                  type="button"
                  aria-label={`Retirer ${share.name} (${share.email})`}
                  onClick={() => {
                    if (words.warning) setQuestion({ from: 'person', userId: share.user_id })
                    else void remove(share)
                  }}
                  className={BUTTON}
                >
                  Retirer
                </button>
              </div>
              {question?.from === 'person' && question.userId === share.user_id && (
                <ConfirmBox
                  title={`Retirer ${share.name} ?`}
                  confirmLabel="Retirer"
                  cancelLabel="Garder"
                  busy={busy}
                  onConfirm={() => confirm(remove(share))}
                  onCancel={() => setQuestion(null)}
                >
                  {words.warning?.('person', withEveryone)}
                </ConfirmBox>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
