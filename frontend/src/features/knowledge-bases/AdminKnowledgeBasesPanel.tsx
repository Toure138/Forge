import { type FormEvent, useId, useState } from 'react'
import type {
  DriveMountStatus,
  DriveMountsSummary,
  KnowledgeBaseAdminItem,
  KnowledgeBaseLevel,
  KnowledgeBaseMember,
  KnowledgeBaseRole,
} from '../../lib/api'
import { MOUNT_STATUS_LABELS } from '../../lib/drive'
import { messageFor } from '../../lib/errors'
import { formatBytes, formatDate } from '../../lib/format'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { MoreAbout } from '../layout/MoreAbout'
import type { CurrentUser } from './KnowledgeBasesPanel'
import { normalizeEmail, useAdminKnowledgeBases } from './useAdminKnowledgeBases'

interface Props {
  orgId: string
  currentUser: CurrentUser
  /** Called after each action: my own bases may have changed (added myself, deleted a base). */
  onChanged: () => void
}

/** FR-12, plan « Frontend »: shown BEFORE any self-addition is sent. */
export const SELF_ADDITION_WARNING =
  'Votre ajout sera visible par tous les membres de la base et inscrit au journal.'

const LEVELS: readonly KnowledgeBaseLevel[] = ['standard', 'confidential']
/** Least access first: the role is chosen by the administrator (FR-12). */
const SELF_ROLES: readonly KnowledgeBaseRole[] = ['reader', 'editor', 'owner']

const isLevel = (value: string): value is KnowledgeBaseLevel =>
  (LEVELS as readonly string[]).includes(value)
const isKbRole = (value: string): value is KnowledgeBaseRole =>
  (SELF_ROLES as readonly string[]).includes(value)

const button = 'rounded border border-slate-300 px-2 py-1 text-sm disabled:opacity-50'

/**
 * Administration of every base of the organization (FR-10, FR-11, FR-12, FR-68), for whoever has
 * `knowledge_bases:administer`: metadata only (no document name, no passage), the badge « sans
 * propriétaire », and the management actions. Managing a base gives no access to its content.
 */
export function AdminKnowledgeBasesPanel({ orgId, currentUser, onChanged }: Props) {
  const admin = useAdminKnowledgeBases(orgId, onChanged)
  const { state, actionError, notice } = admin
  const headingId = useId()

  return (
    <section className="space-y-3">
      <h2 id={headingId} className="text-lg font-semibold">
        Toutes les bases de l'organisation
      </h2>
      <MoreAbout about="la gestion des bases">
        <p>
          Vous gérez ces bases sans en lire le contenu : pour consulter leurs documents, ajoutez-vous
          comme membre.
        </p>
      </MoreAbout>
      {actionError !== null && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(actionError)}
        </p>
      )}
      {notice !== null && (
        <p role="status" className="text-sm text-green-700">
          {notice}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-slate-500">Chargement de toutes les bases…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-red-600">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && state.items.length === 0 && (
        <p className="text-sm text-slate-500">Aucune base dans l'organisation pour l'instant.</p>
      )}
      {state.status === 'ready' && state.items.length > 0 && (
        <ul aria-labelledby={headingId} className="space-y-4">
          {state.items.map((item) => (
            <AdminBase
              // New data from the server resets the card's local choices (level, forms).
              key={`${item.id}:${item.level}:${item.members.length}:${String(item.ownerless)}`}
              item={item}
              currentUser={currentUser}
              admin={admin}
            />
          ))}
        </ul>
      )}
    </section>
  )
}

type Admin = ReturnType<typeof useAdminKnowledgeBases>

/** The confirmation step open on a card, if any. */
type Pending =
  | { kind: 'none' }
  | { kind: 'delete' }
  /** FR-12: adding oneself, or designating oneself as base Owner. */
  | { kind: 'self'; role: KnowledgeBaseRole }

function AdminBase({
  item,
  currentUser,
  admin,
}: {
  item: KnowledgeBaseAdminItem
  currentUser: CurrentUser
  admin: Admin
}) {
  const { busy } = admin
  const [pending, setPending] = useState<Pending>({ kind: 'none' })
  const [level, setLevel] = useState<KnowledgeBaseLevel>(item.level)
  const [ownerEmail, setOwnerEmail] = useState('')
  const headingId = useId()
  const emailId = useId()
  const levelId = useId()
  const isMember = item.members.some((m) => m.user_id === currentUser.id)
  const { name } = item

  const onDesignate = async (e: FormEvent) => {
    e.preventDefault()
    if (ownerEmail.trim() === '') return
    // Designating oneself is an administrator access too (FR-12): the same warning first.
    if (normalizeEmail(ownerEmail) === normalizeEmail(currentUser.email)) {
      setPending({ kind: 'self', role: 'owner' })
      return
    }
    if (await admin.designateOwner(item, ownerEmail)) setOwnerEmail('')
  }

  const onConfirmSelf = async (role: KnowledgeBaseRole) => {
    const added =
      role === 'owner' && isMember
        ? await admin.designateOwner(item, currentUser.email)
        : await admin.addSelf(item, currentUser.email, role)
    if (added) setPending({ kind: 'none' })
  }

  return (
    <li aria-labelledby={headingId} className="space-y-3 rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-baseline gap-2">
        {/* Untrusted (FR-59): React text only. */}
        <h3 id={headingId} className="font-semibold">
          {name}
        </h3>
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700">
          {LEVEL_LABELS[item.level]}
        </span>
        {item.ownerless && (
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
            Sans propriétaire
          </span>
        )}
      </div>
      <p className="text-sm text-slate-600">
        {`${documentCount(item.document_count)} · ${formatBytes(item.size_bytes)} · Créée le ${formatDate(item.created_at)}`}
      </p>
      <p className="text-sm text-slate-600">{driveMounts(item.drive_mounts)}</p>
      <MemberList name={name} members={item.members} />

      <div className="flex flex-wrap items-end gap-6">
        <div className="flex flex-col gap-1">
          <label htmlFor={levelId} className="text-sm font-medium">
            Niveau
          </label>
          <div className="flex gap-2">
            <select
              id={levelId}
              // The visible label starts the name; the base's name tells the cards apart.
              aria-label={`Niveau de ${name}`}
              value={level}
              disabled={busy}
              onChange={(e) => isLevel(e.target.value) && setLevel(e.target.value)}
              className="rounded border border-slate-300 bg-white px-2 py-1 text-sm"
            >
              {LEVELS.map((value) => (
                <option key={value} value={value}>
                  {LEVEL_LABELS[value]}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy || level === item.level}
              onClick={() => void admin.changeLevel(item, level)}
              aria-label={`Changer le niveau de ${name}`}
              className={button}
            >
              Changer le niveau
            </button>
          </div>
        </div>

        <form noValidate onSubmit={(e) => void onDesignate(e)} className="flex flex-col gap-1">
          <label htmlFor={emailId} className="text-sm font-medium">
            Email du Propriétaire de base à désigner
          </label>
          <div className="flex gap-2">
            <input
              id={emailId}
              type="text"
              inputMode="email"
              autoComplete="off"
              maxLength={320}
              value={ownerEmail}
              onChange={(e) => setOwnerEmail(e.target.value)}
              className="rounded border border-slate-300 px-2 py-1 text-sm"
            />
            <button type="submit" disabled={busy} className={button}>
              Désigner Propriétaire de base
            </button>
          </div>
        </form>
      </div>

      <div className="flex flex-wrap gap-2">
        {!isMember && (
          <button
            type="button"
            disabled={busy}
            onClick={() => setPending({ kind: 'self', role: 'reader' })}
            aria-label={`M'ajouter à la base ${name}`}
            className={button}
          >
            M'ajouter à cette base
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => setPending({ kind: 'delete' })}
          aria-label={`Supprimer la base ${name}`}
          className="rounded border border-red-300 px-2 py-1 text-sm text-red-700 disabled:opacity-50"
        >
          Supprimer la base
        </button>
      </div>

      {pending.kind === 'self' && (
        <SelfAdditionConfirm
          name={name}
          role={pending.role}
          // Designating oneself fixes the role; « m'ajouter » lets it be chosen.
          roleFixed={pending.role === 'owner'}
          busy={busy}
          onRole={(role) => setPending({ kind: 'self', role })}
          onConfirm={() => void onConfirmSelf(pending.role)}
          onCancel={() => setPending({ kind: 'none' })}
        />
      )}
      {pending.kind === 'delete' && (
        <div
          role="alertdialog"
          aria-label={`Supprimer la base ${name}`}
          className="space-y-2 rounded border border-red-200 bg-red-50 p-3 text-sm"
        >
          <p>{deletionWarning(name, item.document_count)}</p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void admin.remove(item)}
              className="rounded bg-red-600 px-2 py-1 text-white disabled:opacity-50"
            >
              Confirmer la suppression
            </button>
            <button type="button" onClick={() => setPending({ kind: 'none' })} className={button}>
              Annuler
            </button>
          </div>
        </div>
      )}
    </li>
  )
}

function SelfAdditionConfirm({
  name,
  role,
  roleFixed,
  busy,
  onRole,
  onConfirm,
  onCancel,
}: {
  name: string
  role: KnowledgeBaseRole
  roleFixed: boolean
  busy: boolean
  onRole: (role: KnowledgeBaseRole) => void
  onConfirm: () => void
  onCancel: () => void
}) {
  const roleId = useId()
  const warningId = useId()
  return (
    <div
      role="alertdialog"
      aria-label={roleFixed ? `Me désigner Propriétaire de base de ${name}` : `M'ajouter à la base ${name}`}
      aria-describedby={warningId}
      className="space-y-2 rounded border border-amber-200 bg-amber-50 p-3 text-sm"
    >
      <p id={warningId} className="font-medium text-amber-900">
        {SELF_ADDITION_WARNING}
      </p>
      {!roleFixed && (
        <div className="flex items-center gap-2">
          <label htmlFor={roleId}>Mon rôle dans la base</label>
          <select
            id={roleId}
            value={role}
            onChange={(e) => isKbRole(e.target.value) && onRole(e.target.value)}
            className="rounded border border-slate-300 bg-white px-2 py-1"
          >
            {SELF_ROLES.map((value) => (
              <option key={value} value={value}>
                {KB_ROLE_LABELS[value]}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className="rounded bg-action px-2 py-1 text-white disabled:opacity-50"
        >
          Confirmer mon ajout
        </button>
        <button type="button" onClick={onCancel} className={button}>
          Annuler
        </button>
      </div>
    </div>
  )
}

function MemberList({ name, members }: { name: string; members: KnowledgeBaseMember[] }) {
  if (members.length === 0) return <p className="text-sm text-slate-500">Aucun membre.</p>
  return (
    <ul aria-label={`Membres de ${name}`} className="space-y-0.5 text-sm">
      {members.map((member) => (
        <li key={member.user_id}>
          {`${member.name} · ${member.email} · ${KB_ROLE_LABELS[member.role]}`}
          {member.added_as_admin_at !== null &&
            ` · s'est ajouté en tant qu'administrateur le ${formatDate(member.added_as_admin_at)}`}
        </li>
      ))}
    </ul>
  )
}

const MOUNT_STATUSES: readonly DriveMountStatus[] = [
  'up_to_date',
  'syncing',
  'delayed',
  'suspended',
]

/** Spec 006, FR-16: how many Drive folders are mounted and in which state, never their names. */
function driveMounts({ count, statuses }: DriveMountsSummary): string {
  const states = MOUNT_STATUSES.filter((status) => statuses[status] > 0).map(
    (status) => `${MOUNT_STATUS_LABELS[status]} : ${statuses[status]}`,
  )
  return `Dossiers Drive branchés : ${count}${states.length === 0 ? '' : ` (${states.join(', ')})`}`
}

function documentCount(count: number): string {
  if (count === 0) return 'Aucun document'
  return count === 1 ? '1 document' : `${count} documents`
}

/** What a deletion destroys (FR-3): said before it is confirmed. */
function deletionWarning(name: string, count: number): string {
  if (count === 0) return `La base « ${name} » sera supprimée définitivement.`
  if (count === 1) {
    return `La base « ${name} », son document, son original et ses passages seront supprimés définitivement.`
  }
  return `La base « ${name} », ses ${count} documents, leurs originaux et leurs passages seront supprimés définitivement.`
}
