import { useId, useRef, useState } from 'react'
import type { DriveCallbackResult, DriveConnection } from '../../lib/api'
import { CONNECTION_STATE_LABELS } from '../../lib/drive'
import { DRIVE_RESULT_MESSAGES, messageFor } from '../../lib/errors'
import { MoreAbout } from '../layout/MoreAbout'
import { ConfirmDialog } from './ConfirmDialog'
import { ExportAuthorizationRow } from './ExportAuthorizationRow'
import { PersonalAuthorizationRow } from './PersonalAuthorizationRow'
import type { MyDrive } from './useDriveConnection'

interface Props {
  drive: MyDrive
  /** How the authorization just asked of Google ended (`useDriveResult`), if any. */
  result: DriveCallbackResult | null
  /** An action is asked for: the result shown is no longer current. */
  onAction: () => void
}

const button = 'rounded border border-edge px-3 py-1.5 text-sm disabled:opacity-50'

/**
 * « Mon Drive » (FR-59): the status of my own connection, the address of its account, and the
 * actions the API gives me (`can_connect`, `drive_available`), never deduced from a role.
 * Disconnecting is always possible (FR-9) and asks first. What Google will show and how long the
 * connection lasts (test mode, ADR-0007 G1 and G2) is said before the redirection.
 */
export function MyDrivePanel({ drive, result, onAction }: Props) {
  const { state, busy, actionError } = drive
  const [confirming, setConfirming] = useState(false)
  const [disconnected, setDisconnected] = useState(false)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const disconnectRef = useRef<HTMLButtonElement>(null)
  const hintId = useId()

  const start = () => {
    setDisconnected(false)
    onAction()
  }

  const onConnect = () => {
    start()
    void drive.connect()
  }

  const onDisconnect = async () => {
    start()
    setConfirming(false)
    headingRef.current?.focus()
    setDisconnected(await drive.disconnect())
  }

  const message = disconnected
    ? 'Votre Drive est déconnecté.'
    : result !== null
      ? DRIVE_RESULT_MESSAGES[result]
      : null

  return (
    <section className="max-w-2xl space-y-4">
      <h2 ref={headingRef} tabIndex={-1} className="text-lg font-semibold focus:outline-none">
        Mon Drive
      </h2>
      <MoreAbout about="la connexion de votre Drive">
        <p>
          Connectez votre Google Drive pour brancher des dossiers sur une base et pour lire les
          documents Drive que vous pouvez ouvrir. Cette connexion est personnelle : personne d'autre
          dans vos organisations ne la voit.
        </p>
      </MoreAbout>
      {message !== null && (
        <p role="status" className="rounded bg-control px-3 py-2 text-sm">
          {message}
        </p>
      )}
      {actionError !== null && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(actionError)}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-muted">Chargement de votre connexion Drive…</p>
      )}
      {state.status === 'error' && (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-danger">
            {messageFor(state.code)}
          </p>
          <button type="button" onClick={() => void drive.reload()} className={button}>
            Réessayer
          </button>
        </div>
      )}
      {state.status === 'ready' && (
        <>
          <Status connection={state.connection} />
          {offersConnection(state.connection) && (
            <div className="space-y-2">
              <p id={hintId} className="text-sm text-muted">
                Accès en lecture seule. Google affichera un avertissement : l'application est en
                test. La connexion est à renouveler chaque semaine.
              </p>
              <button
                type="button"
                disabled={busy}
                aria-describedby={hintId}
                onClick={onConnect}
                className="rounded-lg bg-ink px-4 py-2 text-sm text-page disabled:opacity-50"
              >
                {state.connection.state === 'not_connected'
                  ? 'Connecter mon Drive'
                  : 'Renouveler la connexion'}
              </button>
            </div>
          )}
          {state.connection.state !== 'not_connected' && (
            <div className="space-y-2">
              <button
                ref={disconnectRef}
                type="button"
                disabled={busy}
                onClick={() => setConfirming(true)}
                className="rounded border border-danger px-3 py-1.5 text-sm text-danger disabled:opacity-50"
              >
                Déconnecter mon Drive
              </button>
              {confirming && (
                <ConfirmDialog
                  label="Déconnecter mon Drive"
                  confirmLabel="Confirmer la déconnexion"
                  busy={busy}
                  onConfirm={() => void onDisconnect()}
                  onCancel={() => {
                    setConfirming(false)
                    disconnectRef.current?.focus()
                  }}
                >
                  Vous ne pourrez plus lire aucun document venu de Drive dans Forge, et les dossiers
                  que vous avez branchés sur des bases seront suspendus : sans reprise à la date
                  affichée sur ces bases, leurs documents seront supprimés de Forge. Rien n'est
                  modifié dans votre Drive.
                </ConfirmDialog>
              )}
            </div>
          )}
        </>
      )}
      {/* Spec 022: apart from the connection above; withdrawing one leaves the other. */}
      <ExportAuthorizationRow />
      <PersonalAuthorizationRow source="mail" onChanged={() => void drive.reload()} />
      <PersonalAuthorizationRow source="calendar" onChanged={() => void drive.reload()} />
      <PersonalAuthorizationRow source="mail_sending" onChanged={() => void drive.reload()} />
    </section>
  )
}

function Status({ connection }: { connection: DriveConnection }) {
  return (
    <div className="space-y-1 text-sm">
      <p>{`Statut : ${CONNECTION_STATE_LABELS[connection.state]}`}</p>
      {/* The address comes from Google (untrusted, FR-63): React text only. */}
      {connection.email !== null && (
        <p className="break-all">{`Compte Google : ${connection.email}`}</p>
      )}
      {connection.state === 'reconnect_required' && (
        <p className="text-warn">
          Tant que la connexion n'est pas renouvelée, les documents venus de Drive ne sont pas pris
          en compte pour vous, et vos dossiers branchés sont suspendus.
        </p>
      )}
      {!connection.drive_available && (
        <p className="text-warn">{messageFor('drive_unavailable')}</p>
      )}
      {connection.drive_available && !connection.can_connect && (
        <p className="text-muted">
          Vous ne pouvez pas connecter de Drive : il faut pouvoir utiliser les bases de
          connaissances d'au moins une organisation.
        </p>
      )}
    </div>
  )
}

/** Connect or renew: offered only when the API says that it is possible (AC-61, AC-73). */
function offersConnection(connection: DriveConnection): boolean {
  return connection.can_connect && connection.drive_available && connection.state !== 'connected'
}
