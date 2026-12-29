import { useCallback, useEffect, useRef, useState } from 'react'
import { type MailConnection, MAIL_AUTHORIZE_URL, getMailConnection, removeMailConnection } from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { MoreAbout } from '../layout/MoreAbout'
import { useGoogleAuthorization } from '../workflows/useGoogleAuthorization'
import { ConfirmDialog } from './ConfirmDialog'

export function MailAuthorizationRow({ onChanged }: { onChanged: () => void }) {
  const [connection, setConnection] = useState<MailConnection | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const removeButton = useRef<HTMLButtonElement>(null)
  const [removed, setRemoved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reload = useCallback(() => void getMailConnection().then(setConnection, () => setConnection(null)), [])
  useEffect(() => { reload() }, [reload])
  const authorization = useGoogleAuthorization('mail', () => { reload(); onChanged() })
  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await removeMailConnection()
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
    <section aria-label="Lecture de vos courriels" className="space-y-2 border-t border-slate-200 pt-4">
      <h3 ref={heading} tabIndex={-1} className="font-semibold outline-none">Lecture de vos courriels</h3>
      {removed && <p role="status">L’autorisation de lecture des courriels est retirée.</p>}
      <MoreAbout about="la lecture de vos courriels">
        <p>Forge lit uniquement les courriels que vous approuvez. Cette autorisation est personnelle et indépendante de Drive et de l'envoi.</p>
      </MoreAbout>
      {connection !== null && <>
        <p>Lecture : {connection.status === 'active' ? 'Autorisé' : connection.status === 'reconnect_required' ? 'À renouveler' : 'Non autorisé'}</p>
        {connection.google_email && <p className="break-all">Compte Google : {connection.google_email}</p>}
        {!connection.available && <p>La lecture des courriels est indisponible.</p>}
        {connection.available && connection.can_connect && connection.status !== 'active' && (
          <button type="button" className="rounded border px-3 py-1.5" onClick={() => void authorization.start()}
            disabled={authorization.state.status === 'waiting' || authorization.state.status === 'starting'}>Autoriser la lecture de mes courriels</button>
        )}
        {connection.status !== 'none' && <button ref={removeButton} type="button" className="rounded border px-3 py-1.5" onClick={() => setConfirming(true)}>Retirer la lecture des courriels</button>}
      </>}
      {authorization.state.status === 'waiting' && <p role="status">Autorisation en attente. {authorization.state.blocked && <a href={MAIL_AUTHORIZE_URL} target="_blank" rel="noreferrer">Ouvrir Google</a>}</p>}
      {authorization.state.status === 'expired' && <p role="alert">L'autorisation a expiré.</p>}
      {authorization.state.status === 'failed' && <p role="alert">{messageFor(authorization.state.code)}</p>}
      {error && <p role="alert">{error}</p>}
      {confirming && <ConfirmDialog label="Retirer l’autorisation de lecture des courriels" confirmLabel="Confirmer le retrait"
        busy={busy} onConfirm={() => void remove()} onCancel={() => { setConfirming(false); removeButton.current?.focus() }}>
        Forge ne pourra plus lire vos courriels. Vos autres autorisations Google restent indépendantes.
      </ConfirmDialog>}
    </section>
  )
}
