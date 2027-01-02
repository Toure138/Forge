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
import { intoView } from '../layout/intoView'
import { messageFor } from '../../lib/errors'
import { formatBytes, formatDate } from '../../lib/format'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { Icon } from '../layout/Icon'
import { MoreAbout } from '../layout/MoreAbout'
import type { CurrentUser } from './KnowledgeBasesPanel'
import { normalizeEmail, useAdminKnowledgeBases } from './useAdminKnowledgeBases'
import { BADGE, CONFIRM_BUTTON, CONFIRM_DANGER, QUIET_DANGER, SMALL_BUTTON, SMALL_FIELD } from '../agents/styles'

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
    <section className="space-y-4">
      <h2 id={headingId} className="sr-only">
        Toutes les bases de l'organisation
      </h2>
      <MoreAbout about="la gestion des bases">
        <p>
          Vous gérez ces bases sans en lire le contenu : pour consulter leurs documents, ajoutez-vous
          comme membre.
        </p>
      </MoreAbout>
      {actionError !== null && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(actionError)}
        </p>
      )}
      {notice !== null && (
        <p role="status" className="text-sm text-ok">
          {notice}
        </p>
      )}
      {state.status === 'loading' && (
        <p className="text-sm text-muted">Chargement de toutes les bases…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && state.items.length === 0 && (
        <p className="text-sm text-muted">Aucune base dans l'organisation pour l'instant.</p>
      )}
      {state.status === 'ready' && state.items.length > 0 && (
        <ul aria-labelledby={headingId} className="divide-y divide-line border-y border-line">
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
    <li aria-labelledby={headingId}>
      <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-3 rounded-lg px-3 py-3 hover:bg-control/60 [&::-webkit-details-marker]:hidden">
      <div className="min-w-0 flex-1">
      <div className="flex flex-wrap items-center gap-2">
        {/* Untrusted (FR-59): React text only. */}
        <h3 id={headingId} className="font-medium wrap-anywhere">
          {name}
        </h3>
        <span className={`${BADGE} ${item.level === 'confidential' ? 'text-warn' : 'text-muted'}`}>
          {LEVEL_LABELS[item.level]}
        </span>
        {item.ownerless && (
          <span className={`${BADGE} text-warn`}>
            Sans propriétaire
          </span>
        )}
      </div>
      <p className="text-sm text-muted">
        {`${documentCount(item.document_count)} · ${formatBytes(item.size_bytes)} · Créée le ${formatDate(item.created_at)}`}
      </p>
      </div>
      <Icon name="down" className="size-4 text-muted group-open:rotate-180" />
      </summary>
      <div className="space-y-4 px-3 pt-1 pb-5">
      <p className="text-sm text-muted">{driveMounts(item.drive_mounts)}</p>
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
              className={SMALL_FIELD}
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
              className={SMALL_BUTTON}
            >
              Changer le niveau
            </button>
          </div>
        </div>

        <form noValidate onSubmit={(e) => void onDesignate(e)} className="flex flex-col gap-1">
          <label htmlFor={emailId} className="text-sm font-medium">
            Email du Propriétaire de base à désigner
          </label>
          <div className="flex flex-wrap gap-2">
            <input
              id={emailId}
              type="text"
              inputMode="email"
              autoComplete="off"
              maxLength={320}
              value={ownerEmail}
              onChange={(e) => setOwnerEmail(e.target.value)}
              className={SMALL_FIELD}
            />
            <button type="submit" disabled={busy} className={SMALL_BUTTON}>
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
            className={SMALL_BUTTON}
          >
            M'ajouter à cette base
          </button>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => setPending({ kind: 'delete' })}
          aria-label={`Supprimer la base ${name}`}
          className={QUIET_DANGER}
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
          ref={intoView}
          role="alertdialog"
          aria-label={`Supprimer la base ${name}`}
          className="space-y-3 rounded-lg border border-danger bg-page p-4 text-sm"
        >
          <p>{deletionWarning(name, item.document_count)}</p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void admin.remove(item)}
              className={CONFIRM_DANGER}
            >
              Confirmer la suppression
            </button>
            <button type="button" onClick={() => setPending({ kind: 'none' })} className={SMALL_BUTTON}>
              Annuler
            </button>
          </div>
        </div>
      )}
      </div>
      </details>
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
      ref={intoView}
      role="alertdialog"
      aria-label={roleFixed ? `Me désigner Propriétaire de base de ${name}` : `M'ajouter à la base ${name}`}
      aria-describedby={warningId}
      className="space-y-3 rounded-lg border border-warn bg-page p-4 text-sm"
    >
      <p id={warningId} className="font-medium text-warn">
        {SELF_ADDITION_WARNING}
      </p>
      {!roleFixed && (
        <div className="flex items-center gap-2">
          <label htmlFor={roleId}>Mon rôle dans la base</label>
          <select
            id={roleId}
            value={role}
            onChange={(e) => isKbRole(e.target.value) && onRole(e.target.value)}
            className={SMALL_FIELD}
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
          className={CONFIRM_BUTTON}
        >
          Confirmer mon ajout
        </button>
        <button type="button" onClick={onCancel} className={SMALL_BUTTON}>
          Annuler
        </button>
      </div>
    </div>
  )
}

function MemberList({ name, members }: { name: string; members: KnowledgeBaseMember[] }) {
  if (members.length === 0) return <p className="text-sm text-muted">Aucun membre.</p>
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
