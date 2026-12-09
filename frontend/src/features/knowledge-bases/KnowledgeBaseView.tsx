import { useEffect, useState } from 'react'
import { ApiError, type KnowledgeBaseDetail, getKnowledgeBase } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { KB_ROLE_LABELS, LEVEL_LABELS } from '../../lib/knowledgeBases'
import { DocumentList } from './DocumentList'

type ViewState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; base: KnowledgeBaseDetail }

interface Props {
  orgId: string
  kbId: string
}

/**
 * The screen of one base (FR-69). What it offers follows the base's `permissions` returned by the
 * server, never a role. For now it shows the documents only; the upload, the members, the level and
 * the direct search are mounted with T065.
 */
export function KnowledgeBaseView({ orgId, kbId }: Props) {
  const [state, setState] = useState<ViewState>({ status: 'loading' })

  useEffect(() => {
    let mounted = true
    getKnowledgeBase(orgId, kbId)
      .then((base) => mounted && setState({ status: 'ready', base }))
      .catch(
        (error: unknown) =>
          mounted &&
          setState({ status: 'error', code: error instanceof ApiError ? error.code : 'unknown' }),
      )
    return () => {
      mounted = false
    }
  }, [orgId, kbId])

  if (state.status === 'loading') {
    return <p className="text-sm text-slate-500">Chargement de la base…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-sm text-red-600">
        {messageFor(state.code)}
      </p>
    )
  }
  const { base } = state
  return (
    <div className="space-y-6">
      <div>
        {/* Untrusted (FR-59): React text only. */}
        <h2 className="text-lg font-semibold">{base.name}</h2>
        <p className="text-sm text-slate-500">
          {`Niveau : ${LEVEL_LABELS[base.level]} · Mon rôle : ${KB_ROLE_LABELS[base.my_role]}`}
        </p>
      </div>
      <DocumentList orgId={orgId} kbId={kbId} permissions={base.permissions} />
    </div>
  )
}
