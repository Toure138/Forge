import { useId, useRef, useState } from 'react'
import type { DriveExportConnection } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { MoreAbout } from '../layout/MoreAbout'
import { ConfirmDialog } from './ConfirmDialog'
import { useDriveExportConnection } from './useDriveExportConnection'

const STATE_LABELS: Readonly<Record<DriveExportConnection['status'], string>> = {
  none: 'Non autorisé',
  active: 'Autorisé',
  reconnect_required: 'À renouveler',
}

/**
 * « Envoi vers Google Docs et Sheets » in « Mon Drive » (spec 022, FR-19, FR-20): my authorization
 * to send, its account, and « Retirer », asked first. It is given at the first sending, from a
 * result, never here. Withdrawing it leaves my Drive connection as it is.
 */
export function ExportAuthorizationRow() {
  const { state, busy, reload, remove } = useDriveExportConnection()
  const [confirming, setConfirming] = useState(false)
  const [outcome, setOutcome] = useState<{ removed: boolean; failure: string | null } | null>(
    null,
  )
  const headingId = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const removeButton = useRef<HTMLButtonElement>(null)

  const onRemove = async () => {
    setConfirming(false)
    setOutcome(null)
    heading.current?.focus()
    const failure = await remove()
    setOutcome({ removed: true, failure })
  }

  return (
    <section aria-labelledby={headingId} className="space-y-2 border-t border-slate-200 pt-4">
      <h3 id={headingId} ref={heading} tabIndex={-1} className="font-semibold focus:outline-none">
        Envoi vers Google Docs et Sheets
      </h3>
      <MoreAbout about="l'envoi vers Google Docs et Sheets">
        <p>
          Cette autorisation permet à Forge de créer dans votre Google Drive les fichiers que vous
          envoyez depuis le résultat d'un workflow. Forge n'a accès qu'aux fichiers qu'il crée
          lui-même. Elle se donne au premier envoi, et elle est indépendante de la connexion de votre
          Drive.
        </p>
      </MoreAbout>
      {outcome?.failure != null && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(outcome.failure)}
        </p>
      )}
      {outcome?.removed === true && outcome.failure === null && (
        <p role="status" className="rounded bg-slate-100 px-3 py-2 text-sm">
          L'autorisation d'envoi est retirée.
        </p>
      )}
      {state.status === 'loading' && <p className="text-sm text-slate-500">Chargement…</p>}
      {state.status === 'error' && (
        <div className="space-y-2">
          <p role="alert" className="text-sm text-red-600">
            {messageFor(state.code)}
          </p>
          <button
            type="button"
            onClick={() => void reload()}
            className="rounded border border-slate-300 px-3 py-1.5 text-sm"
          >
            Réessayer
          </button>
        </div>
      )}
      {state.status === 'ready' && (
        <>
          <div className="space-y-1 text-sm">
            <p>{`État : ${STATE_LABELS[state.connection.status]}`}</p>
            {/* The address comes from Google: React text only. */}
            {state.connection.google_email !== null && (
              <p className="break-all">{`Compte Google : ${state.connection.google_email}`}</p>
            )}
            {state.connection.status === 'reconnect_required' && (
              <p className="text-amber-700">
                Elle sera demandée à nouveau au prochain envoi.
              </p>
            )}
          </div>
          {state.connection.status !== 'none' && (
            <div className="space-y-2">
              <button
                ref={removeButton}
                type="button"
                disabled={busy}
                onClick={() => setConfirming(true)}
                className="rounded border border-red-300 px-3 py-1.5 text-sm text-red-700 disabled:opacity-50"
              >
                Retirer
              </button>
              {confirming && (
                <ConfirmDialog
                  label="Retirer l'autorisation d'envoi"
                  confirmLabel="Confirmer le retrait"
                  busy={busy}
                  onConfirm={() => void onRemove()}
                  onCancel={() => {
                    setConfirming(false)
                    removeButton.current?.focus()
                  }}
                >
                  Forge ne pourra plus créer de fichiers dans votre Google Drive : l'autorisation
                  est aussi retirée chez Google. Les fichiers déjà créés restent dans votre Drive.
                  Votre connexion Drive n'est pas touchée.
                </ConfirmDialog>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}
