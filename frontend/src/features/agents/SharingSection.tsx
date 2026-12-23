import { type FormEvent, useId, useRef, useState } from 'react'
import {
  type ConfiguredAgentDetail,
  type ConfiguredAgentShare,
  shareConfiguredAgent,
  unshareConfiguredAgent,
  updateConfiguredAgent,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON, FIELD, FIELD_LABEL } from './styles'
import { codeOf } from './useConfiguredAgents'

type Sharing = Pick<ConfiguredAgentDetail, 'shared_with_organization' | 'shares'>

interface Props {
  orgId: string
  /** An agent of mine; the names and addresses of its shares are plain text. */
  agent: ConfiguredAgentDetail
  /** What changed in its sharing, once the server has accepted it. */
  onChange: (sharing: Partial<Sharing>) => void
}

interface Feedback {
  ok: boolean
  text: string
}

/**
 * Who may use an agent (spec 009, FR-6 to FR-8): the whole organization without its Guests, and
 * people added by address. Each change acts at once, unlike the fields of the form. The answer is
 * the same for an unknown person and for one of another organization: nothing here tells them apart.
 */
export function SharingSection({ orgId, agent, onChange }: Props) {
  const [email, setEmail] = useState('')
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [busy, setBusy] = useState(false)
  const addressRef = useRef<HTMLInputElement>(null)
  const id = useId()

  /** One change at a time; a second click meanwhile is ignored, and keeps the focus where it is. */
  const run = async (action: () => Promise<string>) => {
    if (busy) return
    setBusy(true)
    setFeedback(null)
    try {
      setFeedback({ ok: true, text: await action() })
    } catch (error) {
      setFeedback({ ok: false, text: messageFor(codeOf(error)) })
    } finally {
      setBusy(false)
    }
  }

  const shareWithEveryone = (shared: boolean) =>
    run(async () => {
      const { shared_with_organization, shares } = await updateConfiguredAgent(orgId, agent.id, {
        shared_with_organization: shared,
      })
      onChange({ shared_with_organization, shares })
      return shared
        ? "Toute l'organisation peut utiliser cet agent, sauf les Invités."
        : "Cet agent n'est plus partagé avec toute l'organisation."
    })

  const add = (e: FormEvent) => {
    e.preventDefault()
    const address = email.trim()
    if (address === '') return
    void run(async () => {
      const share = await shareConfiguredAgent(orgId, agent.id, address)
      onChange({ shares: [...agent.shares, share] })
      setEmail('')
      return `${share.name} peut utiliser cet agent.`
    })
  }

  const remove = (share: ConfiguredAgentShare) =>
    run(async () => {
      try {
        await unshareConfiguredAgent(orgId, agent.id, share.user_id)
      } catch (error) {
        if (codeOf(error) !== 'share_not_found') throw error // already done elsewhere
      }
      onChange({ shares: agent.shares.filter((s) => s.user_id !== share.user_id) })
      addressRef.current?.focus() // the button goes away with the person
      return `${share.name} ne peut plus utiliser cet agent.`
    })

  return (
    <div className="space-y-6.5">
      <p className="rounded-lg bg-control px-4 py-3.5">
        Partager cet agent ne donne accès à aucune de ses bases.
      </p>
      <label className="flex cursor-pointer items-center gap-3">
        <input
          type="checkbox"
          checked={agent.shared_with_organization}
          onChange={(e) => void shareWithEveryone(e.target.checked)}
          className="size-5 shrink-0 accent-brand"
        />
        <span>
          <span className="block font-medium">Toute l'organisation</span>{' '}
          <span className="block text-sm text-muted">Sauf les Invités, à ajouter un par un</span>
        </span>
      </label>
      <form noValidate onSubmit={add}>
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
            aria-describedby={feedback === null ? undefined : `${id}-feedback`}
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
        {feedback !== null && (
          <p
            id={`${id}-feedback`}
            role={feedback.ok ? 'status' : 'alert'}
            className={`mt-2 text-sm text-pretty wrap-anywhere ${feedback.ok ? 'text-muted' : 'text-danger'}`}
          >
            {feedback.text}
          </p>
        )}
      </form>
      {agent.shares.length === 0 ? (
        <p className="text-muted">Aucune personne ajoutée.</p>
      ) : (
        <ul aria-label="Personnes ajoutées">
          {agent.shares.map((share) => (
            <li
              key={share.user_id}
              className="flex min-h-15.5 items-center justify-between gap-3 border-b border-line py-2"
            >
              <span className="min-w-0">
                <span className="block font-medium wrap-anywhere">{share.name}</span>
                <span className="block truncate text-sm text-muted">{share.email}</span>
              </span>
              <button
                type="button"
                aria-label={`Retirer ${share.name} (${share.email})`}
                onClick={() => void remove(share)}
                className={BUTTON}
              >
                Retirer
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
