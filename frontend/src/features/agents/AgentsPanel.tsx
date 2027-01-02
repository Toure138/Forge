import { useEffect, useRef, useState } from 'react'
import { NO_READABLE_BASE_TITLE, agentAccessLabel, agentContactMessage, worksOnFiles } from '../../lib/agents'
import type {
  ActiveOrganization,
  ConfiguredAgentSummary,
  WaitingRun,
  WorkflowSummary,
} from '../../lib/api'
import { agentPartialAccessMessage } from '../../lib/errors'
import { useArrival } from '../chat/useArrival'
import { PageHeader } from '../layout/PageHeader'
import { MethodScreen, type MethodView } from '../methods/MethodScreen'
import { MethodSheet } from '../methods/MethodSheet'
import { WorkflowRow, WorkflowSheet } from '../workflows/WorkflowRow'
import { WorkflowScreen, type WorkflowView } from '../workflows/WorkflowScreen'
import { type WorkflowsState, useWorkflows } from '../workflows/useWorkflows'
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
  PartFailure,
  SheetFrame,
} from './Catalogue'
import { CreateMenu } from './CreateMenu'
import { byName, matches } from './search'
import { BUTTON, FIELD, MAIN_BUTTON, TOGGLE, coveredBy } from './styles'
import { FavoriteButton } from './FavoriteButton'
import { type ConfiguredAgentsState, useConfiguredAgents } from './useConfiguredAgents'

/** What the tab opens with, instead of its lists. */
export type AgentsStart =
  /** A Mission to keep as a method: its editor (spec 039). */
  | { to: 'keep'; missionId: string }
  /** What a discussion with « Forge » opens (spec 040): `answers` for the questions of a launch. */
  | { to: 'launch'; workflowId: string; answers: readonly (string | null)[] }
  | { to: 'describe'; need: string }
  | { to: 'new_agent'; instructions: string }
  /** One of the lists, with its sheet. */
  | { to: 'item'; id: string }

interface Props {
  organization: ActiveOrganization
  currentUser: { id: string; name: string }
  /** « Discuter »: opens the chat with this agent. */
  onChat: (agentId: string) => void
  /** Opens the chat with a conversation: the plan of a method that waits there (spec 039). */
  onConversation: (conversationId: string) => void
  start?: AgentsStart
}

type View =
  /** `returned`: back from a form or a workflow, whose buttons are gone. */
  | { kind: 'catalogue'; returned: boolean; itemId?: string }
  | { kind: 'create'; instructions?: string }
  /** Until the lists say what it is, and whose. */
  | { kind: 'arriving'; workflowId: string; answers: readonly (string | null)[] }
  | { kind: 'edit'; agentId: string }
  | { kind: 'workflow'; open: WorkflowView }
  | { kind: 'method'; open: MethodView }

function firstView(start: AgentsStart | undefined): View {
  switch (start?.to) {
    case 'keep':
      return { kind: 'method', open: { screen: 'edit', source: { missionId: start.missionId } } }
    case 'launch':
      return { kind: 'arriving', workflowId: start.workflowId, answers: start.answers }
    case 'describe':
      return { kind: 'workflow', open: { screen: 'describe', need: start.need } }
    case 'new_agent':
      return { kind: 'create', instructions: start.instructions }
    case 'item':
      return { kind: 'catalogue', returned: false, itemId: start.id }
    case undefined:
      return { kind: 'catalogue', returned: false }
  }
}

type List = 'mine' | 'shared' | 'admin'

/**
 * The « Agents » tab (`configured_agents:create`): my agents, with my workflows (`workflows:use`,
 * spec 018), those shared with me (spec 020), and every agent of the organization for whoever
 * administers them (`configured_agents:administer`); then the form of one of mine, a workflow, or a
 * method (spec 039), which is listed as one.
 * Another tab unmounts it: the chat reads its list again when it opens.
 */
export function AgentsPanel({
  organization,
  currentUser,
  onChat,
  onConversation,
  start,
}: Props) {
  const [given, setView] = useState<View>(() => firstView(start))
  const [notice, setNotice] = useState<string | null>(null)
  const { state, reload, retry } = useConfiguredAgents(organization.id)
  const canUseWorkflows = organization.permissions.includes('workflows:use')
  const workflows = useWorkflows(organization.id, canUseWorkflows)
  const view = given.kind === 'arriving' ? arrivedAt(given, workflows.state) : given

  if (view === null) return <ListLoading />
  if (view.kind === 'catalogue') {
    return (
      <AgentCatalogue
        organization={organization}
        currentUser={currentUser}
        state={state}
        notice={notice}
        takesFocus={view.returned}
        itemId={view.itemId}
        onReload={reload}
        onRetry={retry}
        onChat={onChat}
        onCreate={() => setView({ kind: 'create' })}
        onEdit={(agentId) => setView({ kind: 'edit', agentId })}
        workflows={workflows}
        onWorkflow={canUseWorkflows ? (open) => setView({ kind: 'workflow', open }) : null}
        onMethod={(open) => setView({ kind: 'method', open })}
      />
    )
  }
  if (view.kind === 'method') {
    return (
      <MethodScreen
        organization={organization}
        initial={view.open}
        onChanged={workflows.reload}
        onLaunched={onConversation}
        onClose={() => {
          setNotice(null)
          setView({ kind: 'catalogue', returned: true })
          workflows.reload()
        }}
      />
    )
  }
  if (view.kind === 'workflow') {
    return (
      <WorkflowScreen
        organization={organization}
        initial={view.open}
        onChanged={workflows.reload}
        onClose={() => {
          setNotice(null)
          setView({ kind: 'catalogue', returned: true })
          workflows.reload() // a run may wait, or no longer
        }}
      />
    )
  }
  return (
    <AgentEditor
      orgId={organization.id}
      agentId={view.kind === 'edit' ? view.agentId : null}
      instructions={view.kind === 'create' ? view.instructions : undefined}
      ownerName={currentUser.name}
      permissions={organization.permissions}
      onChanged={reload}
      onChat={onChat}
      onClose={(message) => {
        setNotice(message ?? null)
        setView({ kind: 'catalogue', returned: true })
        reload()
      }}
    />
  )
}

/** The launch of a workflow or of a method, once the list says which; null while it is read. A
 * workflow that is no longer there gives the lists. */
function arrivedAt(
  { workflowId, answers }: Extract<View, { kind: 'arriving' }>,
  list: WorkflowsState,
): Exclude<View, { kind: 'arriving' }> | null {
  if (list.status === 'loading') return null
  const found =
    list.status === 'ready' ? list.workflows.find((one) => one.id === workflowId) : undefined
  if (found === undefined) return { kind: 'catalogue', returned: false }
  return found.method === null
    ? { kind: 'workflow', open: { screen: 'launch', workflowId, owner: found, answers } }
    : { kind: 'method', open: { screen: 'launch', methodId: workflowId, owner: found, answers } }
}

interface CatalogueProps extends Omit<Props, 'onConversation' | 'start'> {
  state: ConfiguredAgentsState
  /** What was just done in the form (an agent deleted). */
  notice: string | null
  /** The title takes the focus of the screen just left; a notice, if any, then takes it. */
  takesFocus: boolean
  /** The agent or the workflow whose sheet is open at first. */
  itemId?: string
  onReload: () => void
  onRetry: () => void
  onCreate: () => void
  onEdit: (agentId: string) => void
  workflows: ReturnType<typeof useWorkflows>
  /** Opens one of my workflows, or the choice of a new one; null without `workflows:use`. */
  onWorkflow: ((open: WorkflowView) => void) | null
  onMethod: (open: MethodView) => void
}

function AgentCatalogue({
  organization,
  currentUser,
  state,
  notice,
  takesFocus,
  itemId,
  onReload,
  onRetry,
  onChat,
  onCreate,
  onEdit,
  workflows,
  onWorkflow,
  onMethod,
}: CatalogueProps) {
  const canAdminister = organization.permissions.includes('configured_agents:administer')
  const [chosen, setList] = useState<List | null>(null)
  // Until one is chosen: the one that has the item asked for.
  const first: List =
    itemId !== undefined && isReceived(itemId, state, workflows.state) ? 'shared' : 'mine'
  const list = chosen === null || (chosen === 'admin' && !canAdminister) ? first : chosen
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<string | null>(itemId ?? null)
  const [sheetOpen, setSheetOpen] = useState(itemId !== undefined)
  // An object: the same words said twice are still something new.
  const [message, setMessage] = useState(notice === null ? null : { text: notice })
  const title = useArrival<HTMLHeadingElement>(takesFocus)
  const noticeRef = useRef<HTMLParagraphElement>(null)
  // Back from the form, or once a workflow is deleted, what had the focus is gone with it.
  useEffect(() => noticeRef.current?.focus(), [message])

  const lists: readonly { id: List; label: string }[] = [
    { id: 'mine', label: 'Les miens' },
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
          <h1
            ref={title}
            tabIndex={-1}
            className="truncate text-xl leading-tight font-bold outline-none"
          >
            Mes assistants
          </h1>
          <p className="truncate text-sm text-muted">{organization.name}</p>
        </div>
        <CreateMenu
          onAgent={onCreate}
          onWorkflow={onWorkflow === null ? null : () => onWorkflow({ screen: 'choose' })}
        />
      </PageHeader>
      <div
        className={`mr-(--source,0px) min-h-0 flex-1 overflow-y-auto ${coveredBy(sheetOpen)}`}
      >
        <div className="mx-auto max-w-215 px-4 pt-3.5 pb-8 split:px-7">
          <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-line">
            <div role="group" aria-label="Assistants affichés" className="flex flex-wrap gap-x-4 split:gap-x-6">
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
              aria-label="Rechercher un assistant"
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
              {message.text}
            </p>
          )}
          {list === 'admin' ? (
            <AdminAgentsPanel
              organization={organization}
              currentUserId={currentUser.id}
              view={view}
              onChanged={(changed) => (changed === 'workflows' ? workflows.reload() : onReload())}
            />
          ) : (
            <MyAgents
              key={list}
              orgId={organization.id}
              onReload={onReload}
              state={state}
              mine={list === 'mine'}
              view={view}
              onRetry={onRetry}
              onChat={onChat}
              onEdit={onEdit}
              workflows={workflows.state}
              onRetryWorkflows={workflows.retry}
              onWorkflow={onWorkflow}
              onMethod={onMethod}
              onDeleteWorkflow={async ({ id, name, method }) => {
                await workflows.remove(id)
                setSheetOpen(false)
                setMessage({ text: `« ${name} » est ${method === null ? 'supprimé' : 'supprimée'}.` })
              }}
            />
          )}
        </div>
      </div>
    </div>
  )
}

function isReceived(id: string, agents: ConfiguredAgentsState, workflows: WorkflowsState): boolean {
  const all = [
    ...(agents.status === 'ready' ? agents.agents : []),
    ...(workflows.status === 'ready' ? workflows.workflows : []),
  ]
  return all.some((one) => one.id === id && !one.is_owner)
}

/** A line of the list: `id` is that of the agent or of the workflow, never the same for two. */
type Item =
  | { kind: 'agent'; id: string; name: string; agent: ConfiguredAgentSummary }
  | { kind: 'workflow'; id: string; name: string; workflow: WorkflowSummary }

/** The agents as the server orders them, by name; the workflows find their place among them. */
function itemsOf(agents: ConfiguredAgentSummary[], workflows: WorkflowSummary[]): Item[] {
  const items: Item[] = agents.map((agent) => {
    const { id, name } = agent
    return { kind: 'agent', id, name, agent }
  })
  if (workflows.length === 0) return items
  const others = workflows.map((workflow): Item => {
    const { id, name } = workflow
    return { kind: 'workflow', id, name, workflow }
  })
  return [...items, ...others].sort((a, b) => byName(a.name, b.name))
}

function descriptionOf(item: Item): string {
  return item.kind === 'agent' ? item.agent.description : item.workflow.description
}

function MyAgents({
  orgId,
  onReload,
  state,
  mine,
  view,
  onRetry,
  onChat,
  onEdit,
  workflows,
  onRetryWorkflows,
  onWorkflow,
  onMethod,
  onDeleteWorkflow,
}: {
  orgId: string
  onReload: () => void
  state: ConfiguredAgentsState
  /** Mine, or those shared with me: only the server says whose an agent is. */
  mine: boolean
  view: CatalogueView
  onRetry: () => void
  onChat: (agentId: string) => void
  onEdit: (agentId: string) => void
  workflows: WorkflowsState
  onRetryWorkflows: () => void
  onWorkflow: CatalogueProps['onWorkflow']
  onMethod: CatalogueProps['onMethod']
  /** Throws the refusal of the server. */
  onDeleteWorkflow: (workflow: WorkflowSummary) => Promise<void>
}) {
  const onAnswer = (workflow: WorkflowSummary, { run_id }: WaitingRun) =>
    onWorkflow?.({
      screen: 'run',
      workflowId: workflow.id,
      owner: workflow,
      name: workflow.name,
      runId: run_id,
    })
  if (state.status === 'loading' || workflows.status === 'loading') return <ListLoading />
  if (state.status === 'error') return <ListFailure code={state.code} onRetry={onRetry} />
  const items = itemsOf(
    state.agents.filter((a) => a.is_owner === mine),
    workflows.status === 'ready' ? workflows.workflows.filter((w) => w.is_owner === mine) : [],
  )
  const found = items.filter((item) => matches(view.query, item.name, descriptionOf(item)))
  const shown = found.find((item) => item.id === view.selected) ?? found.at(0)
  const failure = workflows.status === 'error' && (
    <PartFailure what="Vos workflows" code={workflows.code} onRetry={onRetryWorkflows} />
  )

  if (shown === undefined) {
    return (
      <>
        {failure}
        {items.length > 0 ? (
          <NothingFound />
        ) : mine ? (
          <ListEmpty title="Vous n'avez pas encore d'assistant">
            Un assistant réunit des bases et des instructions. Créez-en un, puis partagez-le si vous le
            souhaitez.
            {onWorkflow !== null &&
              ' Pour une tâche qui revient souvent, créez un workflow : il enchaîne plusieurs étapes.'}
          </ListEmpty>
        ) : (
          <ListEmpty title="Aucun assistant partagé avec vous">
            Demandez à un collègue de partager le sien.
          </ListEmpty>
        )}
        <SheetFrame view={view} />
      </>
    )
  }
  return (
    <>
      {failure}
      <ul className="mt-3">
        {found.map((item) =>
          item.kind === 'workflow' ? (
            <WorkflowRow
              key={item.id}
              workflow={item.workflow}
              current={item === shown}
              onOpen={() => view.onSelect(item.id)}
              onAnswer={(run) => onAnswer(item.workflow, run)}
            />
          ) : (
            <AgentRow
              key={item.id}
              name={item.name}
              tag={item.agent.has_draft ? 'Brouillon' : undefined}
              detail={item.agent.description}
              side={agentAccessLabel(item.agent)}
              warn={
                item.agent.readable_knowledge_bases === 0 && !worksOnFiles(item.agent)
                  ? 'side'
                  : undefined
              }
              current={item === shown}
              onOpen={() => view.onSelect(item.id)}
            />
          ),
        )}
      </ul>
      {shown.kind === 'workflow' && shown.workflow.method !== null ? (
        <SheetFrame view={view} label="Fiche de la méthode">
          <MethodSheet
            key={shown.id}
            workflow={shown.workflow}
            method={shown.workflow.method}
            onLaunch={() =>
              onMethod({ screen: 'launch', methodId: shown.id, owner: shown.workflow })
            }
            onEdit={() => onMethod({ screen: 'edit', source: { methodId: shown.id } })}
            onDelete={() => onDeleteWorkflow(shown.workflow)}
          />
        </SheetFrame>
      ) : shown.kind === 'workflow' ? (
        <SheetFrame view={view} label="Fiche du workflow">
          <WorkflowSheet
            key={shown.id}
            workflow={shown.workflow}
            onLaunch={() =>
              onWorkflow?.({ screen: 'launch', workflowId: shown.id, owner: shown.workflow })
            }
            onEdit={() => onWorkflow?.({ screen: 'edit', workflowId: shown.id })}
            onAnswer={(run) => onAnswer(shown.workflow, run)}
            onDelete={() => onDeleteWorkflow(shown.workflow)}
          />
        </SheetFrame>
      ) : (
        <SheetFrame view={view}>
          <AgentSheet
            key={shown.id}
            orgId={orgId}
            agent={shown.agent}
            onChanged={onReload}
            onChat={() => onChat(shown.id)}
            onEdit={() => onEdit(shown.id)}
          />
        </SheetFrame>
      )}
    </>
  )
}

/** What the list says of one agent, and what I may do with it: only its owner changes it. */
function AgentSheet({
  orgId,
  agent,
  onChanged,
  onChat,
  onEdit,
}: {
  orgId: string
  agent: ConfiguredAgentSummary
  onChanged: () => void
  onChat: () => void
  onEdit: () => void
}) {
  const readable = agent.readable_knowledge_bases
  const total = agent.total_knowledge_bases
  const canAsk = readable > 0 || worksOnFiles(agent)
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
      <div className="flex flex-wrap gap-2">
          {canAsk && (
            <button type="button" onClick={onChat} className={MAIN_BUTTON}>
              Discuter
            </button>
          )}
          {agent.is_owner && (
            <button type="button" onClick={onEdit} className={BUTTON}>
              Modifier
            </button>
          )}
          <FavoriteButton orgId={orgId} agent={agent} onChanged={onChanged} />
      </div>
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
          { term: 'Vos accès', value: agentAccessLabel(agent), warn: !canAsk },
        ]}
      />
    </div>
  )
}
