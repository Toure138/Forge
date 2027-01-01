import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type KnowledgeBaseDetail, getKnowledgeBase } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { LeaveGuardProvider, useLeaveGuardScope } from '../../lib/leaveGuard'
import { BaseSettings } from './BaseSettings'
import { DocumentList } from './DocumentList'
import { DriveMountsSection } from './DriveMountsSection'
import { LeaveUploadsDialog } from './LeaveUploadsDialog'
import { MembersSection } from './MembersSection'
import { SearchPanel } from './SearchPanel'
import { UploadZone } from './UploadZone'
import { BADGE, ROUND_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { Views } from '../layout/Views'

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
  /** I deleted it, with all that it held. */
  onDeleted: (name: string) => void
}

type View = 'documents' | 'search' | 'members'
const VIEWS: readonly { id: View; label: string }[] = [
  { id: 'documents', label: 'Documents' },
  { id: 'search', label: 'Recherche' },
  { id: 'members', label: 'Membres et niveau' },
]

/** The base is gone, or no longer mine: nothing on this screen can be shown any more. */
function isGone(error: unknown): error is ApiError {
  return (
    error instanceof ApiError &&
    (error.code === 'knowledge_base_not_found' || error.code === 'not_a_knowledge_base_member')
  )
}


/**
 * The screen of one base (FR-69). What it offers follows the base's `permissions` returned by the
 * server, never a role (FR-72): the documents, the Drive folders and the direct search with
 * `kb:read`; the upload, the deletion and the actions on the Drive folders with `kb:write`; the management of the members and of the level with
 * `kb:manage` (inside `MembersSection`). The base is read again after a change of its members or
 * of its level (my permissions may have changed); if it is gone, `onGone` takes the screen back to
 * the list. While an upload is on its way, « Retour à mes bases » asks first (T083).
 * Spec 046 (FR-7): three views. All stay mounted, those not shown are hidden: an upload goes on,
 * and what was typed is kept.
 */
export function KnowledgeBaseView({ orgId, kbId, currentUserId, onBack, onGone, onLeft, onDeleted }: Props) {
  const [state, setState] = useState<ViewState>({ status: 'loading' })
  const [uploads, setUploads] = useState(0)
  const [view, setView] = useState<View>('documents')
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
      aria-label="Retour à mes bases"
      onClick={() => (guard.blocked ? setConfirmingBack(true) : onBack())}
      className={ROUND_BUTTON}
    >
      <Icon name="back" />
    </button>
  )

  if (state.status === 'loading') {
    return <p className="text-sm text-muted">Chargement de la base…</p>
  }
  if (state.status === 'error') {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-sm text-danger">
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
      <div className="space-y-6">
        <div className="flex items-center gap-3">
          {back}
          <div className="min-w-0">
            {/* Untrusted (FR-59): React text only. */}
            <h2 ref={headingRef} tabIndex={-1} className="text-lg leading-tight font-semibold wrap-anywhere focus:outline-none">
              {base.name}
            </h2>
            <p className="text-sm text-muted">{`Mon rôle : ${KB_ROLE_LABELS[base.my_role]}`}</p>
          </div>
          <span
            className={`${BADGE} ml-auto ${base.level === 'confidential' ? 'text-warn' : 'text-muted'}`}
          >
            {LEVEL_LABELS[base.level]}
          </span>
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
        <Views label="Vues de la base" views={VIEWS} shown={view} onShow={setView} />
        <div hidden={view !== 'documents'} className="space-y-8">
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
        </div>
        <div hidden={view !== 'search'}>
          {permissions.includes('kb:read') && (
            <SearchPanel orgId={orgId} knowledgeBaseIds={[kbId]} />
          )}
        </div>
        <div hidden={view !== 'members'}>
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
          {permissions.includes('kb:manage') && (
            <BaseSettings
              orgId={orgId}
              kbId={kbId}
              name={base.name}
              onRenamed={() => void reload()}
              onDeleted={() => onDeleted(base.name)}
            />
          )}
        </div>
      </div>
    </LeaveGuardProvider>
  )
}
