import { useCallback, useEffect, useRef, useState } from 'react'
import type { MailConnection } from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { AUTHORIZATIONS, type PersonalAuthorization } from '../../lib/personalSources'
import { MoreAbout } from '../layout/MoreAbout'
import { useGoogleAuthorization } from '../workflows/useGoogleAuthorization'
import { QUIET_DANGER, SMALL_BUTTON } from '../agents/styles'
import { ConfirmDialog } from './ConfirmDialog'

const STATUS: Readonly<Record<MailConnection['status'], string>> = {
  active: 'Autorisé',
  reconnect_required: 'À renouveler',
  none: 'Non autorisé',
}

/** One authorization of mine at Google, apart from all the others (specs 023, 029 and 041). */
export function PersonalAuthorizationRow({
  source,
  onChanged,
}: {
  source: PersonalAuthorization
  onChanged: () => void
}) {
  const words = AUTHORIZATIONS[source]
  const [connection, setConnection] = useState<MailConnection | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const removeButton = useRef<HTMLButtonElement>(null)
  const [removed, setRemoved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reload = useCallback(
    () => void words.read().then(setConnection, () => setConnection(null)),
    [words],
  )
  useEffect(() => { reload() }, [reload])
  const authorization = useGoogleAuthorization(source, () => { reload(); onChanged() })
  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await words.remove()
      setConfirming(false)
      setRemoved(true)
      heading.current?.focus()
      reload()
      onChanged()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label={words.reading} className="space-y-2 border-t border-line pt-4">
      <h3 ref={heading} tabIndex={-1} className="font-semibold outline-none">{words.reading}</h3>
      {removed && <p role="status">{words.withdrawn}</p>}
      <MoreAbout about={words.about}>
        <p>{words.promise}</p>
      </MoreAbout>
      {connection !== null && <>
        <p className="text-sm">{words.what} : {STATUS[connection.status]}</p>
        {connection.google_email && <p className="text-sm break-all text-muted">Compte Google : {connection.google_email}</p>}
        {!connection.available && <p>{words.unavailable}</p>}
        {connection.available && connection.can_connect && connection.status !== 'active' && (
          <button type="button" className={SMALL_BUTTON} onClick={() => void authorization.start()}
            disabled={authorization.state.status === 'waiting' || authorization.state.status === 'starting'}>{words.authorize}</button>
        )}
        {connection.status !== 'none' && <button ref={removeButton} type="button" className={QUIET_DANGER} onClick={() => setConfirming(true)}>{words.withdraw}</button>}
      </>}
      {authorization.state.status === 'waiting' && <p role="status">Autorisation en attente. {authorization.state.blocked && <a href={words.authorizeUrl} target="_blank" rel="noreferrer">Ouvrir Google</a>}</p>}
      {authorization.state.status === 'expired' && <p role="alert">L'autorisation a expiré.</p>}
      {authorization.state.status === 'failed' && <p role="alert">{messageFor(authorization.state.code)}</p>}
      {error && <p role="alert">{error}</p>}
      {confirming && <ConfirmDialog label={words.dialog} confirmLabel="Confirmer le retrait"
        busy={busy} onConfirm={() => void remove()} onCancel={() => { setConfirming(false); removeButton.current?.focus() }}>
        {words.consequence}
      </ConfirmDialog>}
    </section>
  )
}
