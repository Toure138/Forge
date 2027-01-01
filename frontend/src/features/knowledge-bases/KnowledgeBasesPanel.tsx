import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { ActiveOrganization, KnowledgeBaseLevel, KnowledgeBaseSummary } from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { KB_ROLE_LABELS, KNOWLEDGE_BASE_NAME_MAX, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { AdminKnowledgeBasesPanel } from './AdminKnowledgeBasesPanel'
import { KnowledgeBaseView } from './KnowledgeBaseView'
import { type CreateResult, useKnowledgeBases } from './useKnowledgeBases'
import { BADGE, BUTTON, FIELD, MAIN_BUTTON } from '../agents/styles'
import { Views } from '../layout/Views'

/** The signed-in user, as the administration of the bases needs them (« m'ajouter », FR-12). */
export interface CurrentUser {
  id: string
  email: string
}

interface Props {
  organization: ActiveOrganization
  currentUser: CurrentUser
  /** The base to open first: that of a document found (spec 040). */
  initialBaseId?: string
}

const cell = 'px-3 py-3 text-left align-middle'

type View = 'mine' | 'all'
const VIEWS: readonly { id: View; label: string }[] = [
  { id: 'mine', label: 'Mes bases' },
  { id: 'all', label: 'Gestion' },
]

/**
 * Knowledge bases screen (FR-68, `knowledge_bases:use`): my bases with my role, their level and
 * their number of documents, and the creation of a base with a level chosen explicitly (FR-55);
 * with `knowledge_bases:administer`, the administration of every base (FR-10 to FR-12).
 * A base of mine opens its own screen (FR-69), which replaces the list until « Retour à mes
 * bases », or until the base is found gone (its message is then shown above my bases), or until
 * I leave it by removing my own membership (T084: « Vous avez quitté la base … », not an error).
 * What is offered follows the permissions, never a role; the server stays the authority.
 * Spec 046 (FR-6): the list first; the creation on demand, and the administration in its own view.
 */
export function KnowledgeBasesPanel({ organization, currentUser, initialBaseId }: Props) {
  const { state, reload, create } = useKnowledgeBases(organization.id)
  const [openId, setOpenId] = useState<string | null>(initialBaseId ?? null)
  /** The base to give the focus back to, once back on the list. */
  const [returnTo, setReturnTo] = useState<string | null>(null)
  const [goneCode, setGoneCode] = useState<string | null>(null)
  /** T084: the name of the base I just left. */
  const [leftName, setLeftName] = useState<string | null>(null)
  /** The name of the base I just deleted. */
  const [deletedName, setDeletedName] = useState<string | null>(null)
  const [view, setView] = useState<View>('mine')
  const [creating, setCreating] = useState(false)
  /** The name of the base just created. */
  const [created, setCreated] = useState<string | null>(null)
  const createRef = useRef<HTMLButtonElement>(null)
  // FR-10 to FR-12: for whoever may administer the bases (Owner, Admin), never by role.
  const canAdminister = organization.permissions.includes('knowledge_bases:administer')
  /** Without any base, creating one is all there is to do. */
  const isEmpty = state.status === 'ready' && state.bases.length === 0

  const closeForm = () => {
    setCreating(false)
    setTimeout(() => createRef.current?.focus(), 0)
  }

  /**
   * Back to the list, which is read again (counts, memberships); `code` when the base is gone,
   * `left` when I left it. The focus goes back to the base only when it is still mine.
   */
  const close = ({
    code = null,
    left = null,
    deleted = null,
  }: {
    code?: string | null
    left?: string | null
    deleted?: string | null
  }) => {
    setReturnTo(code === null && left === null && deleted === null ? openId : null)
    setDeletedName(deleted)
    setCreated(null)
    setGoneCode(code)
    setLeftName(left)
    setOpenId(null)
    void reload()
  }

  if (openId !== null) {
    return (
      <KnowledgeBaseView
        key={openId}
        orgId={organization.id}
        kbId={openId}
        currentUserId={currentUser.id}
        onBack={() => close({})}
        onGone={(code) => close({ code })}
        onLeft={(name) => close({ left: name })}
        onDeleted={(name) => close({ deleted: name })}
      />
    )
  }

  return (
    <div className="space-y-6">
      {canAdminister && (
        <Views label="Bases affichées" views={VIEWS} shown={view} onShow={setView} />
      )}
      {view === 'all' && canAdminister ? (
        <AdminKnowledgeBasesPanel
          orgId={organization.id}
          currentUser={currentUser}
          onChanged={() => void reload()}
        />
      ) : (
        <section className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className={canAdminister ? 'sr-only' : 'text-lg font-semibold'}>Mes bases</h2>
            {!isEmpty && !creating && (
              <button
                ref={createRef}
                type="button"
                onClick={() => {
                  setCreated(null)
                  setCreating(true)
                }}
                className={`${MAIN_BUTTON} ml-auto`}
              >
                Créer une base
              </button>
            )}
          </div>
          {goneCode !== null && (
            <p role="alert" className="text-sm text-danger">
              {messageFor(goneCode)}
            </p>
          )}
          {leftName !== null && (
            // Untrusted (FR-59): React text only.
            <p role="status" aria-label="Base quittée" className="text-sm text-ok">
              {`Vous avez quitté la base « ${leftName} ».`}
            </p>
          )}
          {deletedName !== null && (
            <p role="status" className="text-sm text-ok wrap-anywhere">
              {`Base « ${deletedName} » supprimée.`}
            </p>
          )}
          {created !== null && (
            <p role="status" className="text-sm text-ok">
              Base « {created} » créée.
            </p>
          )}
          {isEmpty && <p className="text-sm text-muted">Aucune base pour l'instant.</p>}
          {(creating || isEmpty) && (
            <CreateKnowledgeBaseForm
              onCreate={create}
              onCreated={(name) => {
                setCreated(name)
                closeForm()
              }}
              onCancel={isEmpty ? null : closeForm}
            />
          )}
          {state.status === 'loading' && (
            <p className="text-sm text-muted">Chargement des bases…</p>
          )}
          {state.status === 'error' && (
            <p role="alert" className="text-sm text-danger">
              {messageFor(state.code)}
            </p>
          )}
          {state.status === 'ready' && state.bases.length > 0 && (
            <MyBases bases={state.bases} focusId={returnTo} onOpen={setOpenId} />
          )}
        </section>
      )}
    </div>
  )
}

function MyBases({
  bases,
  focusId,
  onOpen,
}: {
  bases: KnowledgeBaseSummary[]
  /** The base whose screen was just left: its button gets the focus back, once. */
  focusId: string | null
  onOpen: (id: string) => void
}) {
  const returnRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    returnRef.current?.focus()
  }, [])

  return (
    <div className="overflow-x-auto">
      <table aria-label="Mes bases" className="w-full text-sm">
        <thead className="border-b border-line text-muted">
          <tr>
            <th className={cell}>Nom</th>
            <th className={`${cell} max-split:hidden`}>Mon rôle</th>
            <th className={cell}>Niveau</th>
            <th className={`${cell} text-right`}>Documents</th>
          </tr>
        </thead>
        <tbody>
          {bases.map((base) => (
            <tr key={base.id} className="relative border-b border-line hover:bg-control/60">
              <td className={cell}>
                <button
                  type="button"
                  ref={base.id === focusId ? returnRef : undefined}
                  onClick={() => onOpen(base.id)}
                  // The whole line opens the base.
                  className="cursor-pointer text-left text-base font-medium wrap-anywhere after:absolute after:inset-0 pointer-coarse:min-h-11"
                >
                  {/* Untrusted (FR-59): React text only. */}
                  {base.name}
                </button>
              </td>
              <td className={`${cell} text-muted max-split:hidden`}>{KB_ROLE_LABELS[base.my_role]}</td>
              <td className={cell}>
                <span className={base.level === 'confidential' ? `${BADGE} text-warn` : 'text-muted'}>
                  {LEVEL_LABELS[base.level]}
                </span>
              </td>
              <td className={`${cell} text-right tabular-nums`}>{base.document_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const LEVEL_HINTS: Readonly<Record<KnowledgeBaseLevel, string>> = {
  standard: 'Interrogeable avec les modèles autorisés dans votre organisation.',
  confidential:
    'Interrogeable seulement avec les modèles permis pour les bases confidentielles.',
}
const LEVELS: readonly KnowledgeBaseLevel[] = ['standard', 'confidential']

/** Name and level; no level is preselected and nothing is sent without one (FR-55, AC-1). */
function CreateKnowledgeBaseForm({
  onCreate,
  onCreated,
  onCancel,
}: {
  onCreate: (name: string, level: KnowledgeBaseLevel) => Promise<CreateResult>
  onCreated: (name: string) => void
  /** Null when there is nothing to go back to. */
  onCancel: (() => void) | null
}) {
  const [name, setName] = useState('')
  const [level, setLevel] = useState<KnowledgeBaseLevel | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const nameId = useId()
  const errorId = useId()
  const radioName = useId()
  const nameRef = useRef<HTMLInputElement>(null)
  const asked = onCancel !== null
  useEffect(() => {
    if (asked) nameRef.current?.focus()
  }, [asked])

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    const trimmed = name.trim()
    if (trimmed === '') {
      setError('Donnez un nom à la base.')
      return
    }
    if (level === null) {
      setError('Choisissez le niveau de la base : standard ou confidentiel.')
      return
    }
    setError(null)
    setSubmitting(true)
    const result = await onCreate(trimmed, level)
    setSubmitting(false)
    if (!result.ok) {
      setError(errorMessage(result.error))
      return
    }
    onCreated(result.base.name)
  }

  return (
    <section
      onKeyDown={(e) => {
        if (e.key === 'Escape') onCancel?.()
      }}
      className="space-y-4 rounded-xl border border-line p-4 split:p-5"
    >
      <h3 className="font-semibold">Nouvelle base</h3>
      <form noValidate onSubmit={(e) => void onSubmit(e)} className="space-y-4">
        <div className="flex flex-col gap-1">
          <label htmlFor={nameId} className="text-sm font-medium">
            Nom de la base
          </label>
          <input
            ref={nameRef}
            id={nameId}
            value={name}
            maxLength={KNOWLEDGE_BASE_NAME_MAX}
            autoComplete="off"
            onChange={(e) => setName(e.target.value)}
            aria-invalid={error !== null}
            aria-describedby={error !== null ? errorId : undefined}
            className={`${FIELD} max-w-md`}
          />
        </div>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Niveau</legend>
          {LEVELS.map((value) => (
            <label key={value} className="flex cursor-pointer items-start gap-2 py-1 text-sm">
              <input
                type="radio"
                name={radioName}
                value={value}
                checked={level === value}
                onChange={() => setLevel(value)}
                className="mt-1"
              />
              <span>
                <span className="font-medium">{LEVEL_LABELS[value]}</span>
                {/* On the screen for the level chosen; a screen reader has both. */}
                <span className={level === value ? 'text-muted' : 'sr-only'}>
                  {' '}
                  : {LEVEL_HINTS[value]}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={submitting} className={MAIN_BUTTON}>
            Créer la base
          </button>
          {onCancel !== null && (
            <button type="button" onClick={onCancel} className={BUTTON}>
              Annuler
            </button>
          )}
        </div>
        {error !== null && (
          <p id={errorId} role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
      </form>
    </section>
  )
}
