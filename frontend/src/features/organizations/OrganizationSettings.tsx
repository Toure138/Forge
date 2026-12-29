import { type FormEvent, useId, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  leaveOrganization,
  renameOrganization,
  setResultExport,
  setMailAccess,
  type MailAccessMode,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { ROLE_LABELS } from '../../lib/roles'
import { ConfirmBox } from '../agents/ConfirmBox'
import { CopilotSettings } from '../copilot/CopilotSettings'
import { MoreAbout } from '../layout/MoreAbout'
import { ORGANIZATION_NAME_MAX } from './CreateOrganizationForm'

interface Props {
  organization: ActiveOrganization
  /** Called after a rename or a departure: the parent reloads the organizations. */
  onChanged: () => void
}

/** The active organization: rename (`organization:rename`) and leave (`organization:leave`). */
export function OrganizationSettings({ organization, onChanged }: Props) {
  const canRename = organization.permissions.includes('organization:rename')
  const canLeave = organization.permissions.includes('organization:leave')
  const canManageExport = organization.permissions.includes('results:manage_export')

  return (
    <div className="space-y-8">
      <section className="space-y-2">
        <h2 className="text-lg font-semibold">Organisation</h2>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted">Nom</dt>
          <dd>{organization.name}</dd>
          <dt className="text-muted">Votre rôle</dt>
          <dd>{ROLE_LABELS[organization.role]}</dd>
        </dl>
      </section>
      {canRename && <RenameForm organization={organization} onRenamed={onChanged} />}
      {canManageExport && <ResultExportSetting organization={organization} onSet={onChanged} />}
      {organization.permissions.includes('mail:manage') && <MailAccessSetting organization={organization} onSet={onChanged} />}
      {organization.permissions.includes('copilot:manage') && (
        <CopilotSettings organization={organization} onSet={onChanged} />
      )}
      {canLeave && <LeaveSection organization={organization} onLeft={onChanged} />}
    </div>
  )
}

function RenameForm({
  organization,
  onRenamed,
}: {
  organization: ActiveOrganization
  onRenamed: () => void
}) {
  const [name, setName] = useState(organization.name)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const inputId = useId()

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setDone(false)
    const trimmed = name.trim()
    if (trimmed === '') {
      setError("Le nom de l'organisation est obligatoire.")
      return
    }
    setError(null)
    setSubmitting(true)
    try {
      await renameOrganization(organization.id, trimmed)
      setDone(true)
      onRenamed()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Renommer l'organisation</h3>
      <form noValidate onSubmit={(e) => void onSubmit(e)} className="space-y-2">
        <label htmlFor={inputId} className="block text-sm font-medium">
          Nouveau nom
        </label>
        <div className="flex gap-2">
          <input
            id={inputId}
            value={name}
            maxLength={ORGANIZATION_NAME_MAX}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={error !== null}
            className="flex-1 rounded-lg border border-edge px-3 py-2"
          />
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-ink px-4 py-2 text-page disabled:opacity-50"
          >
            Renommer
          </button>
        </div>
        {error !== null && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        {done && (
          <p role="status" className="text-sm text-ok">
            Organisation renommée.
          </p>
        )}
      </form>
    </section>
  )
}

/**
 * Spec 022 (FR-14): whether the results of workflows may be sent to Google Docs and Sheets in this
 * organization; allowed by default. The server records it, and logs who changed it.
 */
function ResultExportSetting({
  organization,
  onSet,
}: {
  organization: ActiveOrganization
  onSet: () => void
}) {
  const [enabled, setEnabled] = useState(organization.result_export_enabled)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const hintId = useId()
  /** One saving at a time, whatever the presses. */
  const busy = useRef(false)

  const onToggle = async (next: boolean) => {
    if (busy.current) return
    busy.current = true
    setError(null)
    setSaved(false)
    setSaving(true)
    setEnabled(next)
    try {
      const updated = await setResultExport(organization.id, next)
      setEnabled(updated.result_export_enabled)
      setSaved(true)
      onSet()
    } catch (err) {
      setEnabled(!next)
      setError(errorMessage(err))
    } finally {
      busy.current = false
      setSaving(false)
    }
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Envoi vers Google</h3>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={enabled}
          // Not `disabled`: a focused box that becomes disabled loses the focus (regles.md).
          aria-disabled={saving}
          aria-describedby={hintId}
          onChange={(e) => void onToggle(e.target.checked)}
          className="size-4"
        />
        Permettre l'envoi vers Google
      </label>
      <MoreAbout about="l'envoi vers Google">
        <p id={hintId}>
          Les membres peuvent envoyer le résultat d'un workflow vers Google Docs ou Google Sheets,
          dans leur propre Google Drive. Un résultat tiré d'une base confidentielle ne sort jamais.
        </p>
      </MoreAbout>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="text-sm text-ok">
          {enabled
            ? "L'envoi vers Google est permis."
            : "L'envoi vers Google est coupé pour toute l'organisation."}
        </p>
      )}
    </section>
  )
}

function LeaveSection({
  organization,
  onLeft,
}: {
  organization: ActiveOrganization
  onLeft: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const onConfirm = async () => {
    setError(null)
    setSubmitting(true)
    try {
      await leaveOrganization(organization.id)
      onLeft()
    } catch (err) {
      setError(errorMessage(err))
      setConfirming(false)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Quitter l'organisation</h3>
      <button
        type="button"
        hidden={confirming}
        onClick={() => setConfirming(true)}
        className="rounded-lg border border-danger px-4 py-2 text-danger"
      >
        Quitter l'organisation
      </button>
      {confirming && (
        <ConfirmBox
          title={`Quitter « ${organization.name} » ?`}
          confirmLabel="Confirmer le départ"
          cancelLabel="Annuler"
          busy={submitting}
          onConfirm={() => void onConfirm()}
          onCancel={() => setConfirming(false)}
        >
          Vous n'aurez plus accès à cette organisation tant qu'on ne vous aura pas invité à nouveau.
        </ConfirmBox>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </section>
  )
}


function MailAccessSetting({ organization, onSet }: { organization: ActiveOrganization; onSet: () => void }) {
  const [mode, setMode] = useState(organization.mail_access)
  const [busy, setBusy] = useState(false)
  const saving = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const update = async (next: MailAccessMode) => {
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setError(null)
    try {
      const updated = await setMailAccess(organization.id, next)
      setMode(updated.mail_access)
      onSet()
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      saving.current = false
      setBusy(false)
    }
  }
  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Lecture des courriels</h3>
      <fieldset className="space-y-2">
        <legend className="text-sm">Accès aux courriels dans les workflows</legend>
        {([['off', 'Coupée'], ['standard', 'Permise'], ['confidential', 'Permise, avec les modèles du confidentiel']] as const).map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input type="radio" name="mail-access" value={value} checked={mode === value} aria-disabled={busy} onChange={() => void update(value)} />
            {label}
          </label>
        ))}
      </fieldset>
      {error !== null && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  )
}
