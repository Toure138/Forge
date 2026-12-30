import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { ActiveOrganization, KnowledgeBaseLevel, KnowledgeBaseSummary } from '../../lib/api'
import { errorMessage, messageFor } from '../../lib/errors'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { AdminKnowledgeBasesPanel } from './AdminKnowledgeBasesPanel'
import { KnowledgeBaseView } from './KnowledgeBaseView'
import { type CreateResult, useKnowledgeBases } from './useKnowledgeBases'

/** Same bounds as `KnowledgeBaseCreate.name` (backend, after stripping spaces). */
export const KNOWLEDGE_BASE_NAME_MAX = 100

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

const cell = 'px-3 py-2 text-left align-middle'

/**
 * Knowledge bases screen (FR-68, `knowledge_bases:use`): my bases with my role, their level and
 * their number of documents, and the creation of a base with a level chosen explicitly (FR-55);
 * with `knowledge_bases:administer`, the administration of every base (FR-10 to FR-12).
 * A base of mine opens its own screen (FR-69), which replaces the list until « Retour à mes
 * bases », or until the base is found gone (its message is then shown above my bases), or until
 * I leave it by removing my own membership (T084: « Vous avez quitté la base … », not an error).
 * What is offered follows the permissions, never a role; the server stays the authority.
 */
export function KnowledgeBasesPanel({ organization, currentUser, initialBaseId }: Props) {
  const { state, reload, create } = useKnowledgeBases(organization.id)
  const [openId, setOpenId] = useState<string | null>(initialBaseId ?? null)
  /** The base to give the focus back to, once back on the list. */
  const [returnTo, setReturnTo] = useState<string | null>(null)
  const [goneCode, setGoneCode] = useState<string | null>(null)
  /** T084: the name of the base I just left. */
  const [leftName, setLeftName] = useState<string | null>(null)

  /**
   * Back to the list, which is read again (counts, memberships); `code` when the base is gone,
   * `left` when I left it. The focus goes back to the base only when it is still mine.
   */
  const close = ({ code = null, left = null }: { code?: string | null; left?: string | null }) => {
    setReturnTo(code === null && left === null ? openId : null)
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
      />
    )
  }

  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Mes bases</h2>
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
        {state.status === 'loading' && (
          <p className="text-sm text-muted">Chargement des bases…</p>
        )}
        {state.status === 'error' && (
          <p role="alert" className="text-sm text-danger">
            {messageFor(state.code)}
          </p>
        )}
        {state.status === 'ready' && state.bases.length === 0 && (
          <p className="text-sm text-muted">Aucune base pour l'instant.</p>
        )}
        {state.status === 'ready' && state.bases.length > 0 && (
          <MyBases bases={state.bases} focusId={returnTo} onOpen={setOpenId} />
        )}
      </section>
      <CreateKnowledgeBaseForm onCreate={create} />
      {/* FR-10 to FR-12: for whoever may administer the bases (Owner, Admin), never by role. */}
      {organization.permissions.includes('knowledge_bases:administer') && (
        <AdminKnowledgeBasesPanel
          orgId={organization.id}
          currentUser={currentUser}
          onChanged={() => void reload()}
        />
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
            <th className={cell}>Mon rôle</th>
            <th className={cell}>Niveau</th>
            <th className={cell}>Documents</th>
          </tr>
        </thead>
        <tbody>
          {bases.map((base) => (
            <tr key={base.id} className="border-b border-line">
              <td className={cell}>
                <button
                  type="button"
                  ref={base.id === focusId ? returnRef : undefined}
                  onClick={() => onOpen(base.id)}
                  className="text-left font-medium text-ink underline decoration-edge underline-offset-3 hover:decoration-ink"
                >
                  {/* Untrusted (FR-59): React text only. */}
                  {base.name}
                </button>
              </td>
              <td className={cell}>{KB_ROLE_LABELS[base.my_role]}</td>
              <td className={cell}>{LEVEL_LABELS[base.level]}</td>
              <td className={cell}>{base.document_count}</td>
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
}: {
  onCreate: (name: string, level: KnowledgeBaseLevel) => Promise<CreateResult>
}) {
  const [name, setName] = useState('')
  const [level, setLevel] = useState<KnowledgeBaseLevel | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const nameId = useId()
  const errorId = useId()
  const radioName = useId()

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setCreated(null)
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
    setName('')
    setLevel(null)
    setCreated(result.base.name)
  }

  return (
    <section className="space-y-3">
      <h3 className="font-semibold">Créer une base</h3>
      <form noValidate onSubmit={(e) => void onSubmit(e)} className="space-y-3">
        <div className="flex flex-col gap-1">
          <label htmlFor={nameId} className="text-sm font-medium">
            Nom de la base
          </label>
          <input
            id={nameId}
            value={name}
            maxLength={KNOWLEDGE_BASE_NAME_MAX}
            autoComplete="off"
            onChange={(e) => setName(e.target.value)}
            aria-invalid={error !== null}
            aria-describedby={error !== null ? errorId : undefined}
            className="max-w-md rounded-lg border border-edge px-3 py-2"
          />
        </div>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Niveau</legend>
          {LEVELS.map((value) => (
            <label key={value} className="flex items-start gap-2 text-sm">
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
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-ink px-4 py-2 text-page disabled:opacity-50"
        >
          Créer la base
        </button>
        {error !== null && (
          <p id={errorId} role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
        {created !== null && (
          <p role="status" className="text-sm text-ok">
            Base « {created} » créée.
          </p>
        )}
      </form>
    </section>
  )
}
