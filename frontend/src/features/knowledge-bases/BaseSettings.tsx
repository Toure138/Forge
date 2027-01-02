import { type FormEvent, useId, useState } from 'react'
import { deleteKnowledgeBase, renameKnowledgeBase } from '../../lib/api'
import { intoView } from '../layout/intoView'
import { errorMessage } from '../../lib/errors'
import { KNOWLEDGE_BASE_NAME_MAX } from '../../lib/knowledgeBases'
import { CONFIRM_DANGER, QUIET_DANGER, SMALL_BUTTON, SMALL_FIELD } from '../agents/styles'

interface Props {
  orgId: string
  kbId: string
  name: string
  onRenamed: () => void
  onDeleted: () => void
}

/** Its name and its end, for whoever manages the base (`kb:manage`; spec 004, FR-3). */
export function BaseSettings({ orgId, kbId, name, onRenamed, onDeleted }: Props) {
  const [typed, setTyped] = useState(name)
  const [error, setError] = useState<string | null>(null)
  const [renamed, setRenamed] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const inputId = useId()

  const run = async (action: () => Promise<unknown>, onDone: () => void) => {
    setError(null)
    setRenamed(false)
    setBusy(true)
    try {
      await action()
      onDone()
    } catch (err) {
      setError(errorMessage(err))
    }
    setBusy(false)
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const wanted = typed.trim()
    if (wanted === '') {
      setError('Le nom de la base est obligatoire.')
      return
    }
    void run(
      () => renameKnowledgeBase(orgId, kbId, wanted),
      () => {
        setRenamed(true)
        onRenamed()
      },
    )
  }

  return (
    <section aria-label="Réglages de la base" className="mt-8 space-y-4 border-t border-line pt-6">
      <form noValidate onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <label htmlFor={inputId} className="text-sm font-medium">
            Nom de la base
          </label>
          <input
            id={inputId}
            value={typed}
            maxLength={KNOWLEDGE_BASE_NAME_MAX}
            onChange={(e) => setTyped(e.target.value)}
            className={SMALL_FIELD}
          />
        </div>
        <button type="submit" disabled={busy} className={SMALL_BUTTON}>
          Renommer
        </button>
      </form>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {renamed && (
        <p role="status" className="text-sm text-ok">
          Base renommée.
        </p>
      )}
      {confirming ? (
        <div
          ref={intoView}
          role="alertdialog"
          aria-label={`Supprimer la base ${name}`}
          className="space-y-3 rounded-lg border border-danger bg-page p-4 text-sm"
        >
          <p className="wrap-anywhere">
            {`La base « ${name} » et tous ses documents seront supprimés définitivement.`}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(() => deleteKnowledgeBase(orgId, kbId), onDeleted)}
              className={CONFIRM_DANGER}
            >
              Confirmer la suppression
            </button>
            <button type="button" onClick={() => setConfirming(false)} className={SMALL_BUTTON}>
              Annuler
            </button>
          </div>
        </div>
      ) : (
        <button type="button" onClick={() => setConfirming(true)} className={QUIET_DANGER}>
          Supprimer la base
        </button>
      )}
    </section>
  )
}
