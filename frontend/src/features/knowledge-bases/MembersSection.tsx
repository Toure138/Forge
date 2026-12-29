import { type FormEvent, useId, useState } from 'react'
import type {
  KnowledgeBaseLevel,
  KnowledgeBaseMember,
  KnowledgeBasePermission,
  KnowledgeBaseRole,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { MoreAbout } from '../layout/MoreAbout'
import { type ActionOutcome, useKbMembers } from './useKbMembers'

interface Props {
  orgId: string
  kbId: string
  /** The base's name, untrusted (FR-59): React text only. */
  baseName: string
  /** The base's level when the screen was opened; the section then keeps the server's answer. */
  level: KnowledgeBaseLevel
  /** Mine in this base (`KnowledgeBaseDetail.permissions`): never a role. */
  permissions: KnowledgeBasePermission[]
  /** The signed-in user: removing this member is leaving the base (T084). */
  currentUserId: string
  /** After a change (my permissions or the level may have changed), or when the base is gone. */
  onChanged: () => void
  /** I removed my own membership: the base is no longer mine (T084). */
  onLeft: () => void
}

const cell = 'px-3 py-2 text-left align-middle'
const button = 'rounded border border-slate-300 px-2 py-1 text-sm disabled:opacity-50'
const select = 'rounded border border-slate-300 bg-white px-2 py-1 text-sm'

const LEVELS: readonly KnowledgeBaseLevel[] = ['standard', 'confidential']
/** Order of a member's row: from the most rights to the least. */
const ROLES: readonly KnowledgeBaseRole[] = ['owner', 'editor', 'reader']
/** Order of the addition: least access first, the default. */
const NEW_MEMBER_ROLES: readonly KnowledgeBaseRole[] = ['reader', 'editor', 'owner']

const isLevel = (value: string): value is KnowledgeBaseLevel =>
  (LEVELS as readonly string[]).includes(value)
const isKbRole = (value: string): value is KnowledgeBaseRole =>
  (ROLES as readonly string[]).includes(value)

/** FR-55, FR-56: what a new level changes, said before it is confirmed. */
const LEVEL_EFFECTS: Readonly<Record<KnowledgeBaseLevel, string>> = {
  confidential:
    "La base ne pourra plus être interrogée qu'avec les modèles permis pour les bases confidentielles, dès le prochain message de chaque conversation.",
  standard:
    "La base pourra être interrogée avec tous les modèles autorisés dans votre organisation, y compris ceux dont les données partent chez un fournisseur.",
}

/**
 * The level and the members of a base (FR-5, FR-12, FR-55, FR-69). Every member sees them, with
 * the mention of an organization Owner or Admin who added themselves (FR-12, AC-17). Managing the
 * members and changing the level are offered with `kb:manage` only, from the base's permissions,
 * never a role; the server stays the authority. Names and addresses are React text only.
 * Removing my own membership has its own warning, then leaves the base (`onLeft`, T084).
 */
export function MembersSection({
  orgId,
  kbId,
  baseName,
  level: initialLevel,
  permissions,
  currentUserId,
  onChanged,
  onLeft,
}: Props) {
  const kb = useKbMembers(orgId, kbId, initialLevel, onChanged)
  const { state, busy, outcome } = kb
  const canManage = permissions.includes('kb:manage')
  const headingId = useId()

  /** My own membership: the screen is left once the server accepted it, and only then. */
  const removeMember = (member: KnowledgeBaseMember) => {
    if (member.user_id !== currentUserId) {
      void kb.remove(member)
      return
    }
    void kb.leave(member).then((left) => {
      if (left) onLeft()
    })
  }

  return (
    <div className="space-y-6">
      <LevelSection
        level={kb.level}
        canManage={canManage}
        busy={busy}
        outcome={outcome?.scope === 'level' ? outcome : null}
        onChange={kb.changeLevel}
      />
      <section aria-labelledby={headingId} className="space-y-3">
        <h3 id={headingId} className="font-semibold">
          Membres
        </h3>
        <Outcome outcome={outcome?.scope === 'members' ? outcome : null} label="Membres" />
        {state.status === 'loading' && (
          <p className="text-sm text-slate-500">Chargement des membres…</p>
        )}
        {state.status === 'error' && (
          <p role="alert" className="text-sm text-red-600">
            {messageFor(state.code)}
          </p>
        )}
        {state.status === 'ready' && state.members.length === 0 && (
          <p className="text-sm text-slate-500">Aucun membre.</p>
        )}
        {state.status === 'ready' && state.members.length > 0 && (
          <div className="overflow-x-auto">
            <table aria-label="Membres de la base" className="w-full text-sm">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className={cell}>Nom</th>
                  <th className={cell}>Email</th>
                  <th className={cell}>Rôle</th>
                  {canManage && (
                    <th className={cell}>
                      <span className="sr-only">Actions</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {state.members.map((member) => (
                  <MemberRow
                    // Each reading resets the row's local choices to what the server kept.
                    key={`${member.user_id}:${member.role}:${state.version}`}
                    member={member}
                    leaving={member.user_id === currentUserId ? baseName : null}
                    canManage={canManage}
                    busy={busy}
                    onChangeRole={(role) => void kb.changeRole(member, role)}
                    onRemove={() => removeMember(member)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {canManage && <AddMemberForm busy={busy} onAdd={kb.add} />}
      </section>
    </div>
  )
}

/** The refusal (message of its code) or the confirmation of the last action of a block. */
function Outcome({ outcome, label }: { outcome: ActionOutcome | null; label: string }) {
  if (outcome === null) return null
  if (outcome.error !== null) {
    return (
      <p role="alert" className="text-sm text-red-600">
        {messageFor(outcome.error)}
      </p>
    )
  }
  return (
    <p role="status" aria-label={label} className="text-sm text-green-700">
      {outcome.notice}
    </p>
  )
}

function LevelSection({
  level,
  canManage,
  busy,
  outcome,
  onChange,
}: {
  level: KnowledgeBaseLevel
  canManage: boolean
  busy: boolean
  outcome: ActionOutcome | null
  onChange: (level: KnowledgeBaseLevel) => Promise<boolean>
}) {
  const [choice, setChoice] = useState<KnowledgeBaseLevel>(level)
  const [confirming, setConfirming] = useState(false)
  const headingId = useId()
  const selectId = useId()

  const onConfirm = async () => {
    setConfirming(false)
    if (!(await onChange(choice))) setChoice(level)
  }

  return (
    <section aria-labelledby={headingId} className="space-y-2">
      <h3 id={headingId} className="font-semibold">
        Niveau
      </h3>
      <p className="text-sm">{`Niveau actuel : ${LEVEL_LABELS[level]}`}</p>
      <Outcome outcome={outcome} label="Niveau" />
      {canManage && (
        <div className="flex flex-col gap-1">
          <label htmlFor={selectId} className="text-sm font-medium">
            Nouveau niveau
          </label>
          <div className="flex gap-2">
            <select
              id={selectId}
              value={choice}
              disabled={busy || confirming}
              onChange={(e) => isLevel(e.target.value) && setChoice(e.target.value)}
              className={select}
            >
              {LEVELS.map((value) => (
                <option key={value} value={value}>
                  {LEVEL_LABELS[value]}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy || confirming || choice === level}
              onClick={() => setConfirming(true)}
              className={button}
            >
              Changer le niveau
            </button>
          </div>
        </div>
      )}
      {canManage && confirming && (
        <div
          role="alertdialog"
          aria-label="Changer le niveau de la base"
          className="space-y-2 rounded border border-amber-200 bg-amber-50 p-3 text-sm"
        >
          <p className="font-medium">{`${LEVEL_LABELS[level]} → ${LEVEL_LABELS[choice]}`}</p>
          <p>{LEVEL_EFFECTS[choice]}</p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void onConfirm()}
              className="rounded bg-action px-2 py-1 text-white disabled:opacity-50"
            >
              Confirmer le changement
            </button>
            <button
              type="button"
              onClick={() => {
                setConfirming(false)
                setChoice(level)
              }}
              className={button}
            >
              Annuler
            </button>
          </div>
        </div>
      )}
    </section>
  )
}

function MemberRow({
  member,
  leaving,
  canManage,
  busy,
  onChangeRole,
  onRemove,
}: {
  member: KnowledgeBaseMember
  /** The base's name when this member is me: removing it is leaving the base (T084). */
  leaving: string | null
  canManage: boolean
  busy: boolean
  onChangeRole: (role: KnowledgeBaseRole) => void
  onRemove: () => void
}) {
  const [role, setRole] = useState<KnowledgeBaseRole>(member.role)
  const [confirming, setConfirming] = useState(false)
  const { name } = member

  return (
    <tr className="border-b border-slate-100">
      {/* Untrusted (FR-59): React text only. */}
      <td className={cell}>
        {name}
        {member.added_as_admin_at !== null && (
          // FR-12, AC-17: shown to every member while the membership lasts.
          <span className="block text-xs text-amber-800">
            {`s'est ajouté en tant qu'administrateur le ${formatDate(member.added_as_admin_at)}`}
          </span>
        )}
      </td>
      <td className={`${cell} break-all`}>{member.email}</td>
      <td className={cell}>
        {canManage ? (
          <div className="flex gap-2">
            <select
              aria-label={`Rôle de ${name}`}
              value={role}
              disabled={busy}
              onChange={(e) => isKbRole(e.target.value) && setRole(e.target.value)}
              className={select}
            >
              {ROLES.map((value) => (
                <option key={value} value={value}>
                  {KB_ROLE_LABELS[value]}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy || role === member.role}
              onClick={() => onChangeRole(role)}
              aria-label={`Changer le rôle de ${name}`}
              className={button}
            >
              Changer le rôle
            </button>
          </div>
        ) : (
          KB_ROLE_LABELS[member.role]
        )}
      </td>
      {canManage && (
        <td className={cell}>
          {confirming ? (
            <div
              role="alertdialog"
              aria-label={leaving === null ? `Retirer ${name} de la base` : `Quitter la base ${leaving}`}
              className="space-y-2 rounded border border-red-200 bg-red-50 p-2"
            >
              <p>
                {leaving === null
                  ? `${name} perdra immédiatement son accès aux documents de la base.`
                  : `Vous allez quitter la base « ${leaving} ». Vous n'y aurez plus accès, sauf si un Propriétaire de base vous y ajoute à nouveau.`}
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setConfirming(false)
                    onRemove()
                  }}
                  className="rounded bg-red-600 px-2 py-1 text-white disabled:opacity-50"
                >
                  {leaving === null ? 'Confirmer le retrait' : 'Quitter la base'}
                </button>
                <button type="button" onClick={() => setConfirming(false)} className={button}>
                  Annuler
                </button>
              </div>
            </div>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirming(true)}
              aria-label={`Retirer ${name} de la base`}
              className="rounded border border-red-300 px-2 py-1 text-red-700 disabled:opacity-50"
            >
              Retirer
            </button>
          )}
        </td>
      )}
    </tr>
  )
}

function AddMemberForm({
  busy,
  onAdd,
}: {
  busy: boolean
  onAdd: (email: string, role: KnowledgeBaseRole) => Promise<boolean>
}) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<KnowledgeBaseRole>('reader')
  const [error, setError] = useState<string | null>(null)
  const headingId = useId()
  const emailId = useId()
  const roleId = useId()
  const errorId = useId()
  const roleHelpId = useId()

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (email.trim() === '') {
      setError("Saisissez l'adresse email de la personne à ajouter.")
      return
    }
    setError(null)
    if (await onAdd(email, role)) {
      setEmail('')
      setRole('reader')
    }
  }

  return (
    <form
      aria-labelledby={headingId}
      noValidate
      onSubmit={(e) => void onSubmit(e)}
      className="space-y-2"
    >
      <h4 id={headingId} className="text-sm font-semibold">
        Ajouter un membre
      </h4>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor={emailId} className="text-sm font-medium">
            Email de la personne à ajouter
          </label>
          <input
            id={emailId}
            type="text"
            inputMode="email"
            autoComplete="off"
            maxLength={320}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            aria-invalid={error !== null}
            aria-describedby={error !== null ? errorId : undefined}
            className="rounded border border-slate-300 px-2 py-1 text-sm"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor={roleId} className="text-sm font-medium">
            Rôle dans la base
          </label>
          <select
            id={roleId}
            aria-describedby={roleHelpId}
            value={role}
            onChange={(e) => isKbRole(e.target.value) && setRole(e.target.value)}
            className={select}
          >
            {NEW_MEMBER_ROLES.map((value) => (
              <option key={value} value={value}>
                {KB_ROLE_LABELS[value]}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" disabled={busy} className={button}>
          Ajouter à la base
        </button>
      </div>
      <MoreAbout about="les rôles">
        <p id={roleHelpId}>
          Un Invité de l'organisation ne peut être que Lecteur. Il interroge la base avec les agents
          partagés avec lui, sans voir la liste des documents ni les télécharger.
        </p>
      </MoreAbout>
      {error !== null && (
        <p id={errorId} role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </form>
  )
}
