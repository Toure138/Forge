import { useEffect, useId, useRef, useState } from 'react'
import type { ActiveOrganization, ConfiguredAgentScope } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { canOwnAgent } from '../../lib/roles'
import { RUNS_MAY_STOP } from '../../lib/workflows'
import {
  AgentRow,
  type CatalogueView,
  Facts,
  ListEmpty,
  ListFailure,
  ListLoading,
  NothingFound,
  PartFailure,
  SheetFrame,
} from './Catalogue'
import { MISSIONS_MAY_STOP } from '../methods/methodWords'
import { ConfirmBox } from './ConfirmBox'
import { byName, matches } from './search'
import { BUTTON, DANGER_BUTTON, FIELD } from './styles'
import { type AdminItem, type AdminView, type MembersState, useAdminAgents } from './useAdminAgents'

const KIND_LABELS: Readonly<Record<AdminItem['kind'], string>> = {
  rag: 'Assistant sur documents',
  workflow: 'Workflow',
}

/** A method (spec 039) is a workflow for its administrators. */
function kindLabel(item: AdminItem): string {
  return item.kind === 'workflow' && item.is_method ? 'Méthode' : KIND_LABELS[item.kind]
}

const SCOPE_LABELS: Readonly<Record<ConfiguredAgentScope, string>> = {
  private: 'Personne',
  people: 'Des personnes désignées',
  organization: "Toute l'organisation, sans les Invités",
}

const NO_OWNER = 'Sans propriétaire'

interface Props {
  organization: ActiveOrganization
  currentUserId: string
  view: CatalogueView
  /** My own agents, or my own workflows, may have changed. */
  onChanged: (view: AdminView) => void
}

/**
 * Every agent of the organization (`configured_agents:administer`, FR-16) and every workflow
 * (`workflows:administer`, spec 020, FR-14), in one list: the name, type, owner, scope and date,
 * never a description, instructions, steps, bases nor runs; to delete one, or to give it another
 * owner. An administrator can neither question an agent nor launch a workflow from here.
 */
export function AdminAgentsPanel({ organization, currentUserId, view, onChanged }: Props) {
  const withWorkflows = organization.permissions.includes('workflows:administer')
  const admin = useAdminAgents(organization.id, withWorkflows, onChanged)
  const { agents, workflows, notice, retry } = admin
  const noticeRef = useRef<HTMLParagraphElement>(null)
  // What was used is gone (an agent deleted, a question closed): the focus goes to its outcome,
  // once the sheet that covers it on a phone is closed.
  const { sheetOpen } = view
  useEffect(() => {
    if (notice !== null) noticeRef.current?.focus()
  }, [notice, sheetOpen])

  if (agents.status === 'loading' || workflows.status === 'loading') return <ListLoading />
  if (agents.status === 'error' && (workflows.status === 'error' || !withWorkflows)) {
    const retryAll = () => {
      retry('agents')
      if (withWorkflows) retry('workflows')
    }
    return <ListFailure code={agents.code} onRetry={retryAll} />
  }
  const partial = agents.status === 'error' || workflows.status === 'error'
  const items = agents.status === 'ready' ? [...agents.items] : []
  // The agents as the server orders them, by name; the workflows find their place among them.
  if (workflows.status === 'ready' && workflows.items.length > 0) {
    items.push(...workflows.items)
    items.sort((a, b) => byName(a.name, b.name))
  }
  const found = items.filter((item) => matches(view.query, item.name))
  const shown = found.find((item) => item.id === view.selected) ?? found.at(0)

  return (
    <>
      <p
        ref={noticeRef}
        role="status"
        tabIndex={-1}
        className="mx-3.5 mt-3 mb-1 text-sm wrap-anywhere text-muted empty:sr-only"
      >
        {notice}
      </p>
      {agents.status === 'error' && (
        <PartFailure what="Les assistants" code={agents.code} onRetry={() => retry('agents')} />
      )}
      {workflows.status === 'error' && (
        <PartFailure
          what="Les workflows"
          code={workflows.code}
          onRetry={() => retry('workflows')}
        />
      )}
      {shown === undefined ? (
        items.length > 0 ? (
          <NothingFound />
        ) : (
          !partial && (
            <ListEmpty title="Aucun assistant dans l'organisation">
              Les assistants {withWorkflows && 'et les workflows '}créés par ses membres apparaîtront
              ici.
            </ListEmpty>
          )
        )
      ) : (
        <ul>
          {found.map((item) => (
            <AgentRow
              key={item.id}
              name={item.name}
              tag={item.kind === 'workflow' ? kindLabel(item) : undefined}
              detail={item.owner?.name ?? NO_OWNER}
              side={formatDate(item.created_at)}
              warn={item.owner === null ? 'detail' : undefined}
              current={item === shown}
              onOpen={() => {
                admin.forget()
                view.onSelect(item.id)
              }}
            />
          ))}
        </ul>
      )}
      <SheetFrame
        view={view}
        label={shown?.kind === 'workflow' ? 'Fiche du workflow' : undefined}
      >
        {shown !== undefined && (
          <AdminSheet
            key={shown.id}
            item={shown}
            currentUserId={currentUserId}
            members={admin.members}
            busy={admin.busy}
            error={admin.actionError}
            onRemove={async () => {
              if (await admin.remove(shown)) view.onCloseSheet()
            }}
            onDesignate={async (userId, done) => {
              if (await admin.designate(shown, userId, done)) view.onCloseSheet()
            }}
          />
        )}
      </SheetFrame>
    </>
  )
}

interface SheetProps {
  item: AdminItem
  currentUserId: string
  members: MembersState
  busy: boolean
  error: string | null
  onRemove: () => Promise<void>
  onDesignate: (userId: string, done: string) => Promise<void>
}

function AdminSheet(props: SheetProps) {
  const { item, busy, error, onRemove } = props
  const [deleting, setDeleting] = useState(false)
  const isWorkflow = item.kind === 'workflow'
  const mayStop = isWorkflow && item.is_method ? MISSIONS_MAY_STOP : RUNS_MAY_STOP

  return (
    <div className="space-y-6">
      <h2 className="text-[1.625rem] leading-tight font-bold wrap-anywhere">{item.name}</h2>
      <Facts
        facts={[
          { term: 'Type', value: kindLabel(item) },
          {
            term: 'Propriétaire',
            value: item.owner?.name ?? NO_OWNER,
            warn: item.owner === null,
          },
          { term: 'Partagé avec', value: SCOPE_LABELS[item.scope] },
          { term: 'Créé le', value: formatDate(item.created_at) },
        ]}
      />
      <div className="space-y-5.5 border-t border-line pt-5.5">
        {error !== null && (
          <p role="alert" className="text-danger">
            {messageFor(error, isWorkflow ? { purpose: item.is_method ? 'method' : 'workflow' } : {})}
          </p>
        )}
        <Designation {...props} />
        <button
          type="button"
          hidden={deleting}
          onClick={() => setDeleting(true)}
          className={DANGER_BUTTON}
        >
          {!isWorkflow
            ? "Supprimer l'assistant"
            : item.is_method
              ? 'Supprimer la méthode'
              : 'Supprimer le workflow'}
        </button>
        {deleting && (
          <ConfirmBox
            title={`Supprimer « ${item.name} » ?`}
            confirmLabel="Supprimer"
            cancelLabel="Garder"
            busy={busy}
            onConfirm={() => void onRemove().then(() => setDeleting(false))}
            onCancel={() => setDeleting(false)}
          >
            {isWorkflow
              ? mayStop
              : 'Plus personne ne pourra continuer ses conversations.'}{' '}
            C'est définitif.
          </ConfirmBox>
        )}
      </div>
    </div>
  )
}

/**
 * The choice of another owner among the members who may own an agent or a workflow (never a
 * Guest), with their address: two of them may have the same name.
 */
function Designation({ item, currentUserId, members, busy, onDesignate }: SheetProps) {
  const [userId, setUserId] = useState('')
  const [asking, setAsking] = useState(false)
  const id = useId()

  if (members.status === 'loading') {
    return <p className="text-sm text-muted">Chargement des membres…</p>
  }
  if (members.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(members.code)}
      </p>
    )
  }
  const eligible = members.members.filter(
    (m) => canOwnAgent(m.role) && m.user_id !== item.owner?.user_id,
  )
  const chosen = eligible.find((m) => m.user_id === userId)
  const isMe = chosen?.user_id === currentUserId
  const isWorkflow = item.kind === 'workflow'

  return (
    <div className="space-y-4">
      <div>
        <label htmlFor={id} className="mb-1.5 block font-semibold">
          Désigner un propriétaire
        </label>
        <div className="flex gap-2">
          <select
            id={id}
            value={chosen?.user_id ?? ''}
            onChange={(e) => {
              setUserId(e.target.value)
              setAsking(false)
            }}
            className={`${FIELD} truncate`}
          >
            <option value="">Choisir une personne</option>
            {eligible.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.user_id === currentUserId ? `${m.name} (vous)` : `${m.name} (${m.email})`}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={chosen === undefined}
            onClick={() => setAsking(true)}
            className={BUTTON}
          >
            Désigner
          </button>
        </div>
      </div>
      {asking && chosen !== undefined && (
        <ConfirmBox
          title={
            isMe
              ? `Devenir propriétaire de « ${item.name} » ?`
              : `Désigner ${chosen.name} (${chosen.email}) propriétaire de « ${item.name} » ?`
          }
          confirmLabel={isMe ? 'Devenir propriétaire' : 'Désigner'}
          cancelLabel="Annuler"
          busy={busy}
          onConfirm={() => {
            const who = isMe ? 'Vous êtes' : `${chosen.name} est`
            const done = `${who} maintenant propriétaire de « ${item.name} ».`
            void onDesignate(chosen.user_id, done).then(() => setAsking(false))
          }}
          onCancel={() => setAsking(false)}
        >
          {isMe &&
            `Vous pourrez lire ses ${isWorkflow ? 'consignes' : 'instructions'}. Cette désignation sera inscrite au journal d'audit. `}
          {isWorkflow && `${item.is_method ? MISSIONS_MAY_STOP : RUNS_MAY_STOP} `}
          {item.owner !== null &&
            `L'ancien propriétaire perd l'accès, sauf si ${isWorkflow ? (item.is_method ? 'elle est partagée' : 'le workflow est partagé') : "l'assistant est partagé"} avec lui.`}
        </ConfirmBox>
      )}
    </div>
  )
}
