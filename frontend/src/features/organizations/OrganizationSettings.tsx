import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  getPublicDataSetting,
  renameOrganization,
  setResultExport,
  setResultFiles,
  setCalendarAccess,
  setMailAccess,
  setPublicData,
  type MailAccessMode,
  type PersonalSource,
} from '../../lib/api'
import { MailRulesSettings } from './MailRulesSettings'
import { MailSendingSettings } from './MailSendingSettings'
import { errorMessage } from '../../lib/errors'
import { ROLE_LABELS } from '../../lib/roles'
import { CopilotSettings } from '../copilot/CopilotSettings'
import { MoreAbout } from '../layout/MoreAbout'
import { SupportSettings } from '../support/SupportSettings'
import { WebSettings } from '../web/WebSettings'
import { ORGANIZATION_NAME_MAX } from './CreateOrganizationForm'
import { DeleteOrganization } from './DeleteOrganization'
import { LeaveOrganization } from './LeaveOrganization'
import { BUTTON, FIELD } from '../agents/styles'

interface Props {
  organization: ActiveOrganization
  /** Called after a rename, a departure or a deletion asked: the parent reloads the organizations. */
  onChanged: () => void
  /** Spec 031: changes with each decision about the support access taken in the banner. */
  supportVersion?: number
  onSupportDecided?: () => void
}

const nothing = () => undefined

/**
 * Spec 046 (FR-12): a line between two settings; on a large screen, the title of each one is on the
 * left, everything else on the right. Said here once, for sections written in several features.
 */
const SETTINGS =
  '-mt-6 divide-y divide-line [&>section]:py-6 split:[&>section]:grid split:[&>section]:grid-cols-[15rem_minmax(0,1fr)] split:[&>section]:gap-x-8 split:[&>section]:gap-y-2 split:[&>section>*]:col-start-2 split:[&>section>*]:my-0 split:[&>section>button]:justify-self-start split:[&>section>h3]:col-start-1 split:[&>section>h3]:row-start-1'

/** The active organization: what it is, its settings, then leaving or deleting it. */
export function OrganizationSettings({
  organization,
  onChanged,
  supportVersion = 0,
  onSupportDecided = nothing,
}: Props) {
  const canRename = organization.permissions.includes('organization:rename')
  const canLeave = organization.permissions.includes('organization:leave')
  const canDelete = organization.permissions.includes('organization:delete')
  const canManageExport = organization.permissions.includes('results:manage_export')

  return (
    <div className={SETTINGS}>
      <h2 className="sr-only">Réglages</h2>
      <section className="space-y-2">
        <h3 className="font-semibold">Organisation</h3>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted">Nom</dt>
          <dd>{organization.name}</dd>
          <dt className="text-muted">Votre rôle</dt>
          <dd>{ROLE_LABELS[organization.role]}</dd>
        </dl>
      </section>
      {canRename && <RenameForm organization={organization} onRenamed={onChanged} />}
      {canManageExport && (
        <>
          <AllowSetting
            title="Envoi vers Google"
            label="Permettre l'envoi vers Google"
            initial={organization.result_export_enabled}
            save={async (next) =>
              (await setResultExport(organization.id, next)).result_export_enabled
            }
            states={[
              "L'envoi vers Google est permis.",
              "L'envoi vers Google est coupé pour toute l'organisation.",
            ]}
            onSet={onChanged}
            about="l'envoi vers Google"
          >
            Les membres peuvent envoyer le résultat d'un workflow vers Google Docs ou Google Sheets,
            dans leur propre Google Drive. Un résultat tiré d'une base confidentielle ne sort
            jamais.
          </AllowSetting>
          <AllowSetting
            title="Fichiers"
            label="Permettre de télécharger un résultat en fichier"
            initial={organization.result_files_enabled}
            save={async (next) => (await setResultFiles(organization.id, next)).result_files_enabled}
            states={[
              'Le téléchargement en fichier est permis.',
              "Le téléchargement en fichier est coupé pour toute l'organisation.",
            ]}
            onSet={onChanged}
            about="les fichiers faits d'un résultat"
          >
            Les membres peuvent télécharger un résultat en Word, en PowerPoint ou en Excel. Un
            fichier tiré d'une base confidentielle porte la mention « Confidentiel » sur chaque
            page.
          </AllowSetting>
        </>
      )}
      {organization.permissions.includes('mail:manage') && <PersonalAccessSetting source="mail" organization={organization} onSet={onChanged} />}
      {organization.permissions.includes('calendar:manage') && <PersonalAccessSetting source="calendar" organization={organization} onSet={onChanged} />}
      {organization.permissions.includes('mail:manage_sending') && (
        <MailSendingSettings orgId={organization.id} onSet={onChanged} />
      )}
      {organization.permissions.includes('mail:manage_sending') &&
        organization.mail_sending !== 'off' && <MailRulesSettings orgId={organization.id} />}
      {organization.permissions.includes('copilot:manage') && (
        <CopilotSettings organization={organization} onSet={onChanged} />
      )}
      {organization.permissions.includes('web:manage') && <WebSettings orgId={organization.id} />}
      {organization.permissions.includes('web:manage') && (
        <PublicDataSetting orgId={organization.id} onSet={onChanged} />
      )}
      {organization.support_available && organization.permissions.includes('support:manage') && (
        <SupportSettings
          orgId={organization.id}
          version={supportVersion}
          onDecided={onSupportDecided}
        />
      )}
      {canLeave && (
        <section className="space-y-2">
          <h3 className="font-semibold">Quitter l'organisation</h3>
          <LeaveOrganization organization={organization} onLeft={onChanged}>
            Vous n'aurez plus accès à cette organisation tant qu'on ne vous aura pas invité à
            nouveau.
          </LeaveOrganization>
        </section>
      )}
      {canDelete && <DeleteOrganization organization={organization} onScheduled={onChanged} />}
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
        <div className="flex max-w-xl gap-2">
          <input
            id={inputId}
            value={name}
            maxLength={ORGANIZATION_NAME_MAX}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={error !== null}
            className={FIELD}
          />
          <button
            type="submit"
            disabled={submitting}
            className={BUTTON}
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

/** Spec 051 (FR-10): what the organization has chosen, whatever the operator allows. */
function PublicDataSetting({ orgId, onSet }: { orgId: string; onSet: () => void }) {
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let isCurrent = true
    getPublicDataSetting(orgId).then(
      (setting) => isCurrent && setEnabled(setting.enabled),
      (err: unknown) => isCurrent && setError(errorMessage(err)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])
  if (enabled === null) {
    return (
      <section className="space-y-2">
        <h3 className="font-semibold">Données publiques</h3>
        {error !== null && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
      </section>
    )
  }
  return (
    <AllowSetting
      title="Données publiques"
      label="Permettre de chercher sur data.gouv.fr"
      initial={enabled}
      save={async (next) => (await setPublicData(orgId, next)).enabled}
      states={[
        'Les données publiques sont permises.',
        "Les données publiques sont coupées pour toute l'organisation.",
      ]}
      onSet={onSet}
      about="les données publiques"
    >
      Les membres peuvent chercher un fichier officiel et le joindre à une discussion. Seuls les mots
      qu'ils tapent dans cette recherche sont envoyés à data.gouv.fr.
    </AllowSetting>
  )
}

/**
 * What an administrator allows or stops for the whole organization, allowed by default: the sending
 * to Google (spec 022, FR-14), the files made from a result (spec 036, FR-15). The server records
 * it, and logs who changed it.
 */
function AllowSetting({
  title,
  label,
  initial,
  save,
  states,
  onSet,
  about,
  children,
}: {
  title: string
  label: string
  initial: boolean
  /** Gives back what the server recorded. */
  save: (next: boolean) => Promise<boolean>
  /** Said once saved: allowed, then stopped. */
  states: readonly [string, string]
  onSet: () => void
  about: string
  children: ReactNode
}) {
  const [enabled, setEnabled] = useState(initial)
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
      setEnabled(await save(next))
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
      <h3 className="font-semibold">{title}</h3>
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
        {label}
      </label>
      <MoreAbout about={about}>
        <p id={hintId}>{children}</p>
      </MoreAbout>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="text-sm text-ok">
          {enabled ? states[0] : states[1]}
        </p>
      )}
    </section>
  )
}

const PERSONAL_ACCESS = {
  mail: {
    title: 'Lecture des courriels',
    legend: 'Accès aux courriels dans les workflows',
    set: setMailAccess,
    of: (organization: ActiveOrganization) => organization.mail_access,
  },
  calendar: {
    title: "Lecture de l'agenda",
    legend: "Accès à l'agenda dans les workflows",
    set: setCalendarAccess,
    of: (organization: ActiveOrganization) => organization.calendar_access,
  },
}

/** What the organization allows of a source of each person (specs 023 and 029). */
function PersonalAccessSetting({ source, organization, onSet }: { source: PersonalSource; organization: ActiveOrganization; onSet: () => void }) {
  const access = PERSONAL_ACCESS[source]
  const [mode, setMode] = useState(access.of(organization))
  const [busy, setBusy] = useState(false)
  const saving = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const update = async (next: MailAccessMode) => {
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setError(null)
    try {
      const updated = await access.set(organization.id, next)
      setMode(access.of(updated))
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
      <h3 className="font-semibold">{access.title}</h3>
      <fieldset className="space-y-2">
        <legend className="text-sm">{access.legend}</legend>
        {([['off', 'Coupée'], ['standard', 'Permise'], ['confidential', 'Permise, avec les modèles du confidentiel']] as const).map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-sm">
            <input type="radio" name={`${source}-access`} value={value} checked={mode === value} aria-disabled={busy} onChange={() => void update(value)} />
            {label}
          </label>
        ))}
      </fieldset>
      {error !== null && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
  )
}
