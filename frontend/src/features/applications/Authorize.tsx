import type { ReactNode } from 'react'
import { messageFor } from '../../lib/errors'
import { QUIET_BUTTON, SMALL_BUTTON } from '../agents/styles'
import {
  type Authorization,
  type GoogleAuthorization,
  useAuthorization,
  useGoogleAuthorization,
} from '../workflows/useGoogleAuthorization'

interface Props {
  name: string
  state: 'to_connect' | 'reconnect'
  onReload: () => void
}

export function ConnectButton({
  name,
  state,
  onClick,
  disabled = false,
}: Pick<Props, 'name' | 'state'> & { onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} className={SMALL_BUTTON}>
      {state === 'reconnect' ? 'Reconnecter' : 'Connecter'}
      <span className="sr-only"> : {name}</span>
    </button>
  )
}

/** At Google, in a window apart. */
export function Authorize({
  kind,
  url,
  onReload,
  ...button
}: Props & { kind: GoogleAuthorization; url: string }) {
  const asked = useGoogleAuthorization(kind, onReload)
  return <Asked {...button} asked={asked} url={url} page="Google" />
}

/** At any publisher (spec 056). */
export function AuthorizeAt({
  authorization,
  onReload,
  ...button
}: Props & { authorization: Authorization }) {
  const asked = useAuthorization(authorization, onReload)
  return <Asked {...button} asked={asked} url={authorization.authorizeUrl} page="la page" />
}

function Asked({
  asked: { state, start, cancel },
  url,
  page,
  ...button
}: Pick<Props, 'name' | 'state'> & {
  asked: ReturnType<typeof useAuthorization>
  url: string
  page: string
}) {
  const isWaiting = state.status === 'waiting' || state.status === 'starting'
  return (
    <>
      <ConnectButton {...button} onClick={() => void start()} disabled={isWaiting} />
      {isWaiting && (
        <button type="button" onClick={cancel} className={QUIET_BUTTON}>
          Annuler
        </button>
      )}
      <Said state={state} url={url} page={page} />
    </>
  )
}

function Said({
  state,
  url,
  page,
}: {
  state: ReturnType<typeof useAuthorization>['state']
  url: string
  page: string
}): ReactNode {
  switch (state.status) {
    case 'waiting':
      return (
        <p role="status" className="basis-full text-sm">
          Autorisation en attente.{' '}
          {state.blocked && (
            <a href={url} target="_blank" rel="noreferrer" className="underline">
              Ouvrir {page}
            </a>
          )}
        </p>
      )
    case 'expired':
      return (
        <p role="alert" className="basis-full text-sm text-warn">
          L'autorisation n'a pas été donnée à temps.
        </p>
      )
    case 'failed':
      return (
        <p role="alert" className="basis-full text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )
    default:
      return null
  }
}
