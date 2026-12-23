import { useEffect, useRef, useState } from 'react'
import { NO_READABLE_BASE_TITLE, agentContactMessage } from '../../lib/agents'
import type { ActiveOrganization, ConfiguredAgentSummary } from '../../lib/api'
import { agentPartialAccessMessage } from '../../lib/errors'
import { PageHeader } from '../layout/PageHeader'
import { AdminAgentsPanel } from './AdminAgentsPanel'
import { AgentEditor } from './AgentEditor'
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
import { matches } from './search'
import { BUTTON, FIELD, MAIN_BUTTON, TOGGLE, coveredBy } from './styles'
import { type ConfiguredAgentsState, useConfiguredAgents } from './useConfiguredAgents'

interface Props {
  organization: ActiveOrganization
  currentUser: { id: string; name: string }
  /** « Discuter »: opens the chat with this agent. */
  onChat: (agentId: string) => void
}

type View = { kind: 'catalogue' } | { kind: 'create' } | { kind: 'edit'; agentId: string }
type List = 'mine' | 'shared' | 'admin'

/**
 * The « Agents » tab (`configured_agents:create`): my agents, those shared with me, and for whoever
 * administers them (`configured_agents:administer`) every agent of the organization; then the form
 * of one of mine. Another tab unmounts it: the chat reads its list again when it opens.
 */
export function AgentsPanel({ organization, currentUser, onChat }: Props) {
  const [view, setView] = useState<View>({ kind: 'catalogue' })
  const [notice, setNotice] = useState<string | null>(null)
  const { state, reload, retry } = useConfiguredAgents(organization.id)

  if (view.kind === 'catalogue') {
    return (
      <AgentCatalogue
        organization={organization}
        currentUser={currentUser}
        state={state}
        notice={notice}
        onReload={reload}
        onRetry={retry}
        onChat={onChat}
        onCreate={() => setView({ kind: 'create' })}
        onEdit={(agentId) => setView({ kind: 'edit', agentId })}
      />
    )
  }
  return (
    <AgentEditor
      orgId={organization.id}
      agentId={view.kind === 'edit' ? view.agentId : null}
      ownerName={currentUser.name}
      onChanged={reload}
      onClose={(message) => {
        setNotice(message ?? null)
        setView({ kind: 'catalogue' })
        reload()
      }}
    />
  )
}

interface CatalogueProps extends Props {
  state: ConfiguredAgentsState
  /** What was just done in the form (an agent deleted). */
  notice: string | null
  onReload: () => void
  onRetry: () => void
  onCreate: () => void
  onEdit: (agentId: string) => void
}

function AgentCatalogue({
  organization,
  currentUser,
  state,
  notice,
  onReload,
  onRetry,
  onChat,
  onCreate,
  onEdit,
}: CatalogueProps) {
  const canAdminister = organization.permissions.includes('configured_agents:administer')
  const [chosen, setList] = useState<List>('mine')
  const list = chosen === 'admin' && !canAdminister ? 'mine' : chosen
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [message, setMessage] = useState(notice)
  const noticeRef = useRef<HTMLParagraphElement>(null)
  // Back from the form, what had the focus is gone with it.
  useEffect(() => noticeRef.current?.focus(), [])

  const lists: readonly { id: List; label: string }[] = [
    { id: 'mine', label: 'Mes agents' },
    { id: 'shared', label: 'Partagés avec moi' },
    ...(canAdminister ? [{ id: 'admin', label: 'Gestion' } as const] : []),
  ]
  const view: CatalogueView = {
    query,
    selected,
    onSelect: (id) => {
      setSelected(id)
      setSheetOpen(true)
    },
    sheetOpen,
    onCloseSheet: () => setSheetOpen(false),
  }

  return (
    <div className="relative isolate flex h-full flex-col split:[--source:min(28.25rem,46%)]">
      <PageHeader className={`mr-(--source,0px) ${coveredBy(sheetOpen)}`}>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-xl leading-tight font-bold">Agents</h1>
          <p className="truncate text-sm text-muted">{organization.name}</p>
        </div>
        <button type="button" onClick={onCreate} className={MAIN_BUTTON}>
          Créer un agent
        </button>
      </PageHeader>
      <div
        className={`mr-(--source,0px) min-h-0 flex-1 overflow-y-auto ${coveredBy(sheetOpen)}`}
      >
        <div className="mx-auto max-w-215 px-4 pt-3.5 pb-8 split:px-7">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line">
            <div role="group" aria-label="Agents affichés" className="flex flex-wrap gap-x-4 split:gap-x-6">
              {lists.map(({ id, label }) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={list === id}
                  onClick={() => {
                    setList(id)
                    setSelected(null)
                    setSheetOpen(false)
                    setMessage(null)
                  }}
                  className={`${TOGGLE} max-split:text-[0.9375rem]`}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              type="search"
              aria-label="Rechercher un agent"
              placeholder="Rechercher"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className={`${FIELD} my-1.5 max-w-110 flex-[1_1_12.5rem]`}
            />
          </div>
          {message !== null && (
            <p
              ref={noticeRef}
              role="status"
              tabIndex={-1}
              className="mx-3.5 mt-3 text-sm wrap-anywhere text-muted"
            >
              {message}
            </p>
          )}
          {list === 'admin' ? (
            <AdminAgentsPanel
              organization={organization}
              currentUserId={currentUser.id}
              view={view}
              onChanged={onReload}
            />
          ) : (
            <MyAgents
              key={list}
              state={state}
              mine={list === 'mine'}
              view={view}
              onRetry={onRetry}
              onChat={onChat}
              onEdit={onEdit}
            />
          )}
        </div>
      </div>
    </div>
  )
}

/** « Vos accès »: how many of the bases of the agent I can read, never which ones (FR-11). */
function accessLabel(agent: ConfiguredAgentSummary): string {
  const { readable_knowledge_bases: readable, total_knowledge_bases: total } = agent
  if (readable === 0) return 'Aucune base accessible'
  const bases = `${readable} base${readable > 1 ? 's' : ''}`
  return readable === total ? bases : `${bases} sur ${total}`
}

function MyAgents({
  state,
  mine,
  view,
  onRetry,
  onChat,
  onEdit,
}: {
  state: ConfiguredAgentsState
  /** Mine, or those shared with me: only the server says whose an agent is. */
  mine: boolean
  view: CatalogueView
  onRetry: () => void
  onChat: (agentId: string) => void
  onEdit: (agentId: string) => void
}) {
  if (state.status === 'loading') return <ListLoading />
  if (state.status === 'error') return <ListFailure code={state.code} onRetry={onRetry} />
  const agents = state.agents.filter((a) => a.is_owner === mine)
  const found = agents.filter((a) => matches(view.query, a.name, a.description))
  const shown = found.find((a) => a.id === view.selected) ?? found.at(0)

  if (shown === undefined) {
    return (
      <>
        {agents.length > 0 ? (
          <NothingFound />
        ) : mine ? (
          <ListEmpty title="Vous n'avez pas encore d'agent">
            Un agent réunit des bases et des instructions. Créez-en un, puis partagez-le si vous le
            souhaitez.
          </ListEmpty>
        ) : (
          <ListEmpty title="Aucun agent partagé avec vous">
            Demandez à un collègue de partager le sien.
          </ListEmpty>
        )}
        <SheetFrame view={view} />
      </>
    )
  }
  return (
    <>
      <ul className="mt-3">
        {found.map((agent) => (
          <AgentRow
            key={agent.id}
            name={agent.name}
            detail={agent.description}
            side={accessLabel(agent)}
            warn={agent.readable_knowledge_bases === 0 ? 'side' : undefined}
            current={agent === shown}
            onOpen={() => view.onSelect(agent.id)}
          />
        ))}
      </ul>
      <SheetFrame view={view}>
        <AgentSheet
          agent={shown}
          onChat={() => onChat(shown.id)}
          onEdit={() => onEdit(shown.id)}
        />
      </SheetFrame>
    </>
  )
}

/** What the list says of one agent, and what I may do with it: only its owner changes it. */
function AgentSheet({
  agent,
  onChat,
  onEdit,
}: {
  agent: ConfiguredAgentSummary
  onChat: () => void
  onEdit: () => void
}) {
  const readable = agent.readable_knowledge_bases
  const total = agent.total_knowledge_bases
  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-[1.625rem] leading-tight font-bold wrap-anywhere">{agent.name}</h2>
        {agent.description !== '' && (
          <p className="mt-1.5 text-pretty wrap-anywhere whitespace-pre-line text-muted">
            {agent.description}
          </p>
        )}
      </div>
      {(readable > 0 || agent.is_owner) && (
        <div className="flex flex-wrap gap-2">
          {readable > 0 && (
            <button type="button" onClick={onChat} className={MAIN_BUTTON}>
              Discuter
            </button>
          )}
          {agent.is_owner && (
            <button type="button" onClick={onEdit} className={BUTTON}>
              Modifier
            </button>
          )}
        </div>
      )}
      {readable < total && (
        <p className="rounded-lg bg-page px-4 py-3.5 text-pretty wrap-anywhere">
          {readable === 0
            ? `${NO_READABLE_BASE_TITLE}. ${agentContactMessage(agent)}`
            : agentPartialAccessMessage({ readable, total })}
        </p>
      )}
      <Facts
        facts={[
          {
            term: 'Propriétaire',
            value: agent.is_owner ? 'Vous' : (agent.owner_name ?? 'Sans propriétaire'),
            warn: !agent.is_owner && agent.owner_name === null,
          },
          { term: 'Vos accès', value: accessLabel(agent), warn: readable === 0 },
        ]}
      />
    </div>
  )
}
