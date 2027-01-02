import { useEffect, useRef, useState } from 'react'
import type { ConfirmationDecision, ConfirmationEvent } from '../../lib/api'
import { MoreAbout } from '../layout/MoreAbout'
import { ExternalArguments } from './ExternalCall'

export function ConfirmationCard({ confirmation, onDecide, disabled }: {
  confirmation: ConfirmationEvent; onDecide: (decision: ConfirmationDecision) => void; disabled: boolean
}) {
  const title = useRef<HTMLHeadingElement>(null)
  const used = useRef(false)
  const [submitted, setSubmitted] = useState(false)
  const [expired, setExpired] = useState(() => Date.parse(confirmation.expires_at) <= Date.now())
  useEffect(() => {
    title.current?.focus()
    const delay = Math.min(2147483647, Math.max(0, Date.parse(confirmation.expires_at) - Date.now()))
    const timer = window.setTimeout(() => setExpired(Date.parse(confirmation.expires_at) <= Date.now()), delay)
    return () => clearTimeout(timer)
  }, [confirmation.expires_at])
  function decide(decision: ConfirmationDecision) {
    if (used.current || disabled || Date.parse(confirmation.expires_at) <= Date.now()) return
    used.current = true
    setSubmitted(true)
    onDecide(decision)
  }
  return <section className="my-3 space-y-3 rounded-xl border border-edge p-4 text-sm break-words">
    <h3 ref={title} tabIndex={-1} role="heading" className="font-semibold" aria-live="polite">Confirmation requise</h3>
    <div>
      <p className="font-semibold">{confirmation.server.name}</p>
      <p className="text-muted">{confirmation.server.host} · {confirmation.tool}</p>
    </div>
    {/* What leaves, whole and first; then the words of the service itself, often long and technical. */}
    <ExternalArguments args={confirmation.arguments} />
    {confirmation.description.trim() !== '' && <MoreAbout about={`l'outil ${confirmation.tool}`} label="Ce que dit le service">
      <p className="whitespace-pre-wrap">{confirmation.description}</p>
    </MoreAbout>}
    <p>Ces informations seront envoyées à {confirmation.server.name}. Ce qu'il fera ensuite ne dépend plus de Forge.</p>
    {expired ? <p role="status">Demande expirée. Rien n'est parti.</p> :
      <div className="flex flex-wrap gap-2">
        <button type="button" className="min-h-11 rounded-lg bg-brand px-3 text-on-brand disabled:opacity-50"
          disabled={disabled || submitted} onClick={() => decide('approve')}>Autoriser cet appel</button>
        <button type="button" className="min-h-11 rounded-lg border border-edge px-3 disabled:opacity-50"
          disabled={disabled || submitted} onClick={() => decide('refuse')}>Refuser</button>
      </div>}
  </section>
}
