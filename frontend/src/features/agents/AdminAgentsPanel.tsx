import { useEffect, useId, useRef, useState } from 'react'
import type {
  ActiveOrganization,
  ConfiguredAgentAdminItem,
  ConfiguredAgentKind,
  ConfiguredAgentScope,
} from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { canOwnAgent } from '../../lib/roles'
import {
  AgentRow,
  type CatalogueView,
  Facts,
  ListEmpty,
  ListFailure,
  ListLoading,
  NothingFound,
  SheetFrame,
} from './Catalogue'
import { ConfirmBox } from './ConfirmBox'
import { matches } from './search'
import { BUTTON, DANGER_BUTTON, FIELD } from './styles'
import { type MembersState, useAdminAgents } from './useAdminAgents'

const KIND_LABELS: Readonly<Record<ConfiguredAgentKind, string>> = { rag: 'Agent sur documents' }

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
  /** My own agents may have changed. */
  onChanged: () => void
}

/**
 * Every agent of the organization (`configured_agents:administer`, FR-16): its name, type, owner,
 * scope and date, never its description, instructions nor bases; to delete it, or to give it
 * another owner. An administrator cannot question an agent from here.
 */
export function AdminAgentsPanel({ organization, currentUserId, view, onChanged }: Props) {
  const admin = useAdminAgents(organization.id, onChanged)
  const { state, notice } = admin
  const noticeRef = useRef<HTMLParagraphElement>(null)
  // What was used is gone (an agent deleted, a question closed): the focus goes to its outcome,
  // once the sheet that covers it on a phone is closed.
  const { sheetOpen } = view
  useEffect(() => {
    if (notice !== null) noticeRef.current?.focus()
  }, [notice, sheetOpen])

  if (state.status === 'loading') return <ListLoading />
  if (state.status === 'error') {
    return <ListFailure code={state.code} onRetry={() => void admin.retry()} />
  }
  const found = state.items.filter((item) => matches(view.query, item.name))
  const shown = found.find((item) => item.id === view.selected) ?? found.at(0)

  return (
    <>
      <p
        ref={noticeRef}
        role="status"
        tabIndex={-1}
        className="mx-3.5 mt-3 mb-1 text-sm wrap-anywhere text-muted"
      >
        {notice ??
          "Tous les agents de l'organisation, sans leurs instructions ni leurs conversations."}
      </p>
      {shown === undefined ? (
        state.items.length > 0 ? (
          <NothingFound />
        ) : (
          <ListEmpty title="Aucun agent dans l'organisation">
            Les agents créés par ses membres apparaîtront ici.
          </ListEmpty>
        )
      ) : (
        <ul>
          {found.map((item) => (
            <AgentRow
              key={item.id}
              name={item.name}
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
      <SheetFrame view={view}>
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
  item: ConfiguredAgentAdminItem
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

  return (
    <div className="space-y-6">
      <h2 className="text-[1.625rem] leading-tight font-bold wrap-anywhere">{item.name}</h2>
      <Facts
        facts={[
          { term: 'Type', value: KIND_LABELS[item.kind] },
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
            {messageFor(error)}
          </p>
        )}
        <Designation {...props} />
        <button
          type="button"
          hidden={deleting}
          onClick={() => setDeleting(true)}
          className={DANGER_BUTTON}
        >
          Supprimer l'agent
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
            Plus personne ne pourra continuer ses conversations. C'est définitif.
          </ConfirmBox>
        )}
      </div>
    </div>
  )
}

/**
 * The choice of another owner among the members who may own an agent (never a Guest), with their
 * address: two of them may have the same name.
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
            "Vous pourrez lire ses instructions. Cette désignation sera inscrite au journal d'audit. "}
          {item.owner !== null &&
            "L'ancien propriétaire perd l'accès, sauf si l'agent est partagé avec lui."}
        </ConfirmBox>
      )}
    </div>
  )
}
