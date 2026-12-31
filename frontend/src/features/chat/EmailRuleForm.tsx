import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import {
  ApiError,
  type EmailRule,
  type EveryDays,
  LOGIN_URL,
  type PlaceKind,
  type RuleDraft,
  type RuleEmail,
  type RuleTerms,
  type RuleTrial,
  activateRule,
  getRuleDraft,
  getSession,
  setCsrfToken,
  tryRule,
} from '../../lib/api'
import { EVERY_LABELS, KIND_LABELS, placesOf, ruleProblem } from '../../lib/emailRules'
import { messages } from '../../lib/emails'
import { errorMessage } from '../../lib/errors'
import { formatDeadline } from '../../lib/format'
import { BUTTON, DARK_BUTTON, FIELD, FIELD_LABEL } from '../agents/styles'

const KINDS = Object.keys(KIND_LABELS) as PlaceKind[]
const MOST_DAYS = 90
const DAYS = 60

interface Props {
  orgId: string
  missionId: string
  /** Of the emails on the screen: the rule is made of these, and of no others. */
  version: number
  onClose: () => void
}

/**
 * « Automatiser ces envois » (spec 045, FR-1 to FR-3): the whole text, the kind of each value, the
 * limits, then a trial that shows every message. Only the trial on the screen can be activated: any
 * change takes it away. What the table, a document or a model wrote stays plain text.
 */
export function EmailRuleForm({ orgId, missionId, version, onClose }: Props) {
  const [draft, setDraft] = useState<RuleDraft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [made, setMade] = useState<EmailRule | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const titleId = useId()

  useEffect(() => {
    let isCurrent = true
    getRuleDraft(orgId, missionId).then(
      (read) => isCurrent && setDraft(read),
      (failure: unknown) => isCurrent && setError(errorMessage(failure)),
    )
    heading.current?.focus()
    return () => {
      isCurrent = false
    }
  }, [orgId, missionId])

  return (
    <section
      aria-labelledby={titleId}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        event.stopPropagation()
        onClose()
      }}
      className="space-y-4 border-t border-line pt-4"
    >
      <h5 id={titleId} ref={heading} tabIndex={-1} className="font-bold outline-none">
        Envoi automatique
      </h5>
      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {error}
        </p>
      )}
      {made !== null ? (
        <>
          <p role="status">Activé jusqu'à {formatDeadline(made.ends_at)}.</p>
          <button type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </>
      ) : draft !== null ? (
        <Terms
          orgId={orgId}
          missionId={missionId}
          version={version}
          draft={draft}
          onMade={(rule) => {
            setMade(rule)
            heading.current?.focus()
          }}
          onClose={onClose}
        />
      ) : (
        error !== null && (
          <button type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        )
      )}
    </section>
  )
}

function Terms({ orgId, missionId, version, draft, onMade, onClose }: Props & {
  draft: RuleDraft
  onMade: (rule: EmailRule) => void
}) {
  const [subject, setSubject] = useState(draft.subject)
  const [text, setText] = useState(draft.text)
  const [kinds, setKinds] = useState<Readonly<Record<string, PlaceKind>>>(() =>
    Object.fromEntries(draft.places.map(({ name, kind }) => [name, kind])),
  )
  const [perSending, setPerSending] = useState(draft.most)
  const [perDay, setPerDay] = useState(draft.most)
  const [every, setEvery] = useState<EveryDays>(7)
  const [days, setDays] = useState(DAYS)
  const [trial, setTrial] = useState<RuleTrial | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** The sign-in is too old: another one, in another tab, keeps what is written here. */
  const [mustSignIn, setMustSignIn] = useState(false)
  const [isBusy, setBusy] = useState(false)
  const busy = useRef(false)
  const alive = useRef(true)
  const id = useId()
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const names = placesOf(subject, text)
  const kindOf = (name: string): PlaceKind => kinds[name] ?? 'name'
  const terms: RuleTerms = {
    mission_id: missionId,
    version,
    subject,
    text,
    places: names.map((name) => ({ name, kind: kindOf(name) })),
    per_sending: perSending,
    per_day: perDay,
    every_days: every,
    days,
  }
  /** What the trial showed is not what would leave any more. */
  const changing =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      set(value)
      setTrial(null)
      setError(null)
    }

  const ask = async (question: () => Promise<void>) => {
    if (busy.current) return
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      await question()
    } catch (failure) {
      if (!alive.current) return
      const code = failure instanceof ApiError ? failure.code : null
      if (code === 'recent_login_required') setMustSignIn(true)
      else {
        if (code === 'rule_changed') setTrial(null)
        setError(
          failure instanceof ApiError && code === 'rule_incomplete'
            ? ruleProblem(failure.reason)
            : errorMessage(failure),
        )
      }
    } finally {
      busy.current = false
      if (alive.current) setBusy(false)
    }
  }

  const tryIt = (event: FormEvent) => {
    event.preventDefault()
    const wrong = LIMITS.find(([, value, most]) => !isWithin(value, most))
    if (wrong !== undefined) {
      setError(`${wrong[0]} : de 1 à ${wrong[2]}.`)
      return
    }
    void ask(async () => {
      const found = await tryRule(orgId, terms)
      if (alive.current) setTrial(found)
    })
  }
  const activate = () =>
    void ask(async () => {
      if (trial === null) return
      // Signed in again in another tab: this page still holds the token of the former session.
      if (mustSignIn) {
        setCsrfToken((await getSession()).csrf_token)
        setMustSignIn(false)
      }
      const rule = await activateRule(orgId, terms, trial.digest)
      if (alive.current) onMade(rule)
    })

  const LIMITS: readonly [string, number, number, (value: number) => void][] = [
    ['Messages par envoi', perSending, draft.most, setPerSending],
    ['Messages par jour', perDay, 30, setPerDay],
    ['Durée en jours', days, MOST_DAYS, setDays],
  ]
  return (
    <form noValidate onSubmit={tryIt} className="space-y-4">
      <Origin draft={draft} />
      <div>
        <label htmlFor={`${id}-subject`} className={FIELD_LABEL}>
          Objet
        </label>
        <input
          id={`${id}-subject`}
          maxLength={200}
          value={subject}
          onChange={(event) => changing(setSubject)(event.target.value)}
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
          maxLength={5000}
          value={text}
          onChange={(event) => changing(setText)(event.target.value)}
          className={FIELD}
        />
      </div>
      {names.length > 0 && (
        <fieldset className="space-y-2">
          <legend className="mb-1.5 font-semibold">Valeurs attendues</legend>
          {names.map((name, place) => (
            <div key={name} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <label htmlFor={`${id}-kind-${place}`} className="min-w-32 wrap-anywhere">
                {name}
              </label>
              <select
                id={`${id}-kind-${place}`}
                value={kindOf(name)}
                onChange={(event) =>
                  changing(setKinds)({ ...kinds, [name]: event.target.value as PlaceKind })
                }
                className={`${FIELD} max-w-60`}
              >
                {KINDS.map((kind) => (
                  <option key={kind} value={kind}>
                    {KIND_LABELS[kind]}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </fieldset>
      )}
      <div className="grid gap-3 split:grid-cols-3">
        {LIMITS.map(([label, value, most, set], place) => (
          <div key={label}>
            <label htmlFor={`${id}-limit-${place}`} className={FIELD_LABEL}>
              {label}
            </label>
            <input
              id={`${id}-limit-${place}`}
              type="number"
              min={1}
              max={most}
              value={Number.isNaN(value) ? '' : value}
              onChange={(event) => changing(set)(event.target.valueAsNumber)}
              className={FIELD}
            />
          </div>
        ))}
      </div>
      <div>
        <label htmlFor={`${id}-every`} className={FIELD_LABEL}>
          À la même adresse
        </label>
        <select
          id={`${id}-every`}
          value={every}
          onChange={(event) => changing(setEvery)(Number(event.target.value) as EveryDays)}
          className={FIELD}
        >
          {EVERY_LABELS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      {trial !== null && <Trial trial={trial} />}
      {error !== null && (
        <p role="alert" className="text-pretty text-danger">
          {error}
        </p>
      )}
      {trial !== null && (
        <p className="text-pretty text-warn">
          Une fois activé, ces messages partiront de votre Gmail sans vous demander.
          {draft.replaces && ' Votre règle actuelle sera remplacée.'}
        </p>
      )}
      {mustSignIn && (
        <p role="alert" className="text-pretty">
          Reconnectez-vous, puis activez.{' '}
          <a href={LOGIN_URL} target="_blank" rel="noreferrer" className="underline">
            Se reconnecter
          </a>
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {trial === null ? (
          <button type="submit" aria-disabled={isBusy} className={DARK_BUTTON}>
            Essayer
          </button>
        ) : (
          <button type="button" aria-disabled={isBusy} onClick={activate} className={DARK_BUTTON}>
            Activer
          </button>
        )}
        <button type="button" onClick={onClose} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}

const isWithin = (value: number, most: number) =>
  Number.isInteger(value) && value >= 1 && value <= most

/** To whom, and by which calculation: a rule keeps both as they are. */
function Origin({ draft: { recipients, sources, steps } }: { draft: RuleDraft }) {
  const titleId = useId()
  return (
    <div>
      <h6 id={titleId} className="font-semibold">
        Destinataires
      </h6>
      {recipients.length > 0 ? (
        <p className="break-all">{recipients.join(', ')}</p>
      ) : (
        <>
          <p className="wrap-anywhere">
            {sources
              .map(({ name, knowledge_base: base }) => (base === null ? name : `${name} (${base})`))
              .join(', ')}
          </p>
          <ol aria-labelledby={titleId} className="mt-1 list-decimal space-y-1 pl-5">
            {steps.map((step, place) => (
              <li key={place} className="wrap-anywhere">
                {step}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  )
}

function Trial({ trial }: { trial: RuleTrial }) {
  const counts = [
    [trial.soon, 'déjà écrit récemment'],
    [trial.set_aside, 'sans adresse valable'],
  ] as const
  return (
    <div className="space-y-3">
      <Shown title={`${messages(trial.emails.length)} sans clic`} emails={trial.emails} />
      {trial.waiting.length > 0 && (
        <Shown title={`${messages(trial.waiting.length)} à confirmer`} emails={trial.waiting} />
      )}
      {counts.map(
        ([count, label]) =>
          count > 0 && (
            <p key={label} className="text-warn">
              {count} {label}
            </p>
          ),
      )}
    </div>
  )
}

function Shown({ title, emails }: { title: string; emails: readonly RuleEmail[] }) {
  const titleId = useId()
  return (
    <div>
      <h6 id={titleId} className="mb-1.5 font-semibold" role="status">
        {title}
      </h6>
      {emails.length > 0 && (
        <ol aria-labelledby={titleId} className="max-h-96 space-y-2 overflow-y-auto">
          {emails.map(({ to, subject, text }, place) => (
            <li key={place} className="rounded-lg border border-line px-4 py-2">
              <p className="font-semibold break-all">{to}</p>
              <p className="wrap-anywhere text-sm">{subject}</p>
              <p className="mt-2 wrap-anywhere whitespace-pre-wrap">{text}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
