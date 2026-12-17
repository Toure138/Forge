import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type KnowledgeBaseDetail, getKnowledgeBase } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { KB_ROLE_LABELS } from '../../lib/knowledgeBases'
import { LeaveGuardProvider, useLeaveGuardScope } from '../../lib/leaveGuard'
import { DocumentList } from './DocumentList'
import { DriveMountsSection } from './DriveMountsSection'
import { LeaveUploadsDialog } from './LeaveUploadsDialog'
import { MembersSection } from './MembersSection'
import { SearchPanel } from './SearchPanel'
import { UploadZone } from './UploadZone'

type ViewState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; base: KnowledgeBaseDetail }

interface Props {
  orgId: string
  kbId: string
  /** The signed-in user (T084: removing their own membership is leaving the base). */
  currentUserId: string
  /** « Retour à mes bases ». */
  onBack: () => void
  /** The base no longer exists for me (deleted, or I am no longer a member): its error code. */
  onGone: (code: string) => void
  /** I removed my own membership (T084): the base's name, untrusted (React text only). */
  onLeft: (name: string) => void
}

/** The base is gone, or no longer mine: nothing on this screen can be shown any more. */
function isGone(error: unknown): error is ApiError {
  return (
    error instanceof ApiError &&
    (error.code === 'knowledge_base_not_found' || error.code === 'not_a_knowledge_base_member')
  )
}

const button = 'rounded border border-slate-300 px-3 py-1.5 text-sm'

/**
 * The screen of one base (FR-69). What it offers follows the base's `permissions` returned by the
 * server, never a role (FR-72): the documents, the Drive folders and the direct search with
 * `kb:read`; the upload, the deletion and the actions on the Drive folders with `kb:write`; the management of the members and of the level with
 * `kb:manage` (inside `MembersSection`). The base is read again after a change of its members or
 * of its level (my permissions may have changed); if it is gone, `onGone` takes the screen back to
 * the list. While an upload is on its way, « Retour à mes bases » asks first (T083).
 */
export function KnowledgeBaseView({ orgId, kbId, currentUserId, onBack, onGone, onLeft }: Props) {
  const [state, setState] = useState<ViewState>({ status: 'loading' })
  const [uploads, setUploads] = useState(0)
  /** T083: « Retour à mes bases » asked while files were on their way. */
  const [confirmingBack, setConfirmingBack] = useState(false)
  const guard = useLeaveGuardScope()
  const mounted = useRef(true)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const backRef = useRef<HTMLButtonElement>(null)
  const focused = useRef(false)
  const onGoneRef = useRef(onGone)
  useEffect(() => {
    onGoneRef.current = onGone
  })
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    let active = true
    getKnowledgeBase(orgId, kbId)
      .then((base) => active && setState({ status: 'ready', base }))
      .catch((error: unknown) => {
        if (!active) return
        if (isGone(error)) onGoneRef.current(error.code)
        else setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' })
      })
    return () => {
      active = false
    }
  }, [orgId, kbId])

  // The screen replaces the list: its heading takes the focus once, when it appears.
  useEffect(() => {
    if (state.status !== 'ready' || focused.current) return
    focused.current = true
    headingRef.current?.focus()
  }, [state.status])

  /** After a change of the members or of the level; another failure keeps what is shown. */
  const reload = useCallback(async () => {
    try {
      const base = await getKnowledgeBase(orgId, kbId)
      if (mounted.current) setState({ status: 'ready', base })
    } catch (error) {
      if (mounted.current && isGone(error)) onGoneRef.current(error.code)
    }
  }, [orgId, kbId])

  const back = (
    <button
      ref={backRef}
      type="button"
      onClick={() => (guard.blocked ? setConfirmingBack(true) : onBack())}
      className={button}
    >
      Retour à mes bases
    </button>
  )

  if (state.status === 'loading') {
    return <p className="text-sm text-slate-500">Chargement de la base…</p>
  }
  if (state.status === 'error') {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-sm text-red-600">
          {messageFor(state.code)}
        </p>
        {back}
      </div>
    )
  }
  const { base } = state
  const { permissions } = base
  return (
    <LeaveGuardProvider value={guard.report}>
      <div className="space-y-8">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            {/* Untrusted (FR-59): React text only. */}
            <h2 ref={headingRef} tabIndex={-1} className="text-lg font-semibold focus:outline-none">
              {base.name}
            </h2>
            <p className="text-sm text-slate-500">{`Mon rôle : ${KB_ROLE_LABELS[base.my_role]}`}</p>
          </div>
          {back}
        </div>
        {confirmingBack && (
          <LeaveUploadsDialog
            onStay={() => {
              setConfirmingBack(false)
              backRef.current?.focus()
            }}
            onLeave={onBack}
          />
        )}
        {permissions.includes('kb:write') && (
          <UploadZone orgId={orgId} kbId={kbId} onUploaded={() => setUploads((n) => n + 1)} />
        )}
        <DocumentList
          orgId={orgId}
          kbId={kbId}
          permissions={permissions}
          refreshToken={uploads}
        />
        {permissions.includes('kb:read') && (
          <DriveMountsSection orgId={orgId} kbId={kbId} permissions={permissions} />
        )}
        {permissions.includes('kb:read') && (
          <SearchPanel orgId={orgId} knowledgeBaseIds={[kbId]} />
        )}
        <MembersSection
          orgId={orgId}
          kbId={kbId}
          baseName={base.name}
          level={base.level}
          permissions={permissions}
          currentUserId={currentUserId}
          onChanged={() => void reload()}
          onLeft={() => onLeft(base.name)}
        />
      </div>
    </LeaveGuardProvider>
  )
}
