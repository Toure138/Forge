import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { ActivityPanel } from './features/activity/ActivityPanel'
import { MissionNotice } from './features/activity/MissionNotice'
import { ActivityToggleContext, toValidate } from './features/activity/activity'
import { useActivity } from './features/activity/useActivity'
import { useActivityPanel } from './features/activity/useActivityPanel'
import { createPortal, flushSync } from 'react-dom'
import { AgentsPanel, type AgentsStart } from './features/agents/AgentsPanel'
import { UnsavedAgentBox } from './features/agents/UnsavedAgentBox'
import { DataSourcesPanel } from './features/data-sources/DataSourcesPanel'
import { useCompanyData } from './features/data-sources/useCompanyData'
import { ToolServersPanel } from './features/tool-servers/ToolServersPanel'
import { ApplicationsPanel, type Wish } from './features/applications/ApplicationsPanel'
import {
  CompanyDataAllowed,
  DriveFilesAllowed,
  PublicDataAllowed,
  mayUsePublicData,
} from './features/applications/allowed'
import { AuditLogPanel } from './features/audit/AuditLogPanel'
import { AuthProvider } from './features/auth/AuthProvider'
import { LoginPage } from './features/auth/LoginPage'
import { useAuth } from './features/auth/useAuth'
import { ChatPanel } from './features/chat/ChatPanel'
import { FORGE_AGENT } from './features/chat/useChat'
import {
  ConversationChangedContext,
  DraftMemoryContext,
  createDraftMemory,
} from './features/chat/chatDraft'
import { SCREEN_LABELS } from './lib/forge'
import { HistoryPanel } from './features/history/HistoryPanel'
import { RecentConversations } from './features/history/RecentConversations'
import { useRecent } from './features/history/useRecent'
import { MyBrowsers } from './features/copilot/MyBrowsers'
import { MyDrivePanel } from './features/drive/MyDrivePanel'
import { MyEmailRules } from './features/drive/MyEmailRules'
import { type MyDrive, useDriveConnection } from './features/drive/useDriveConnection'
import { useDriveResult } from './features/drive/useDriveResult'
import { KnowledgeBasesPanel } from './features/knowledge-bases/KnowledgeBasesPanel'
import { LeaveUploadsDialog } from './features/knowledge-bases/LeaveUploadsDialog'
import { AppFrame } from './features/layout/AppFrame'
import { Brand, Icon, type IconName } from './features/layout/Icon'
import { PageHeader, PageTitle } from './features/layout/PageHeader'
import { useAppMenu } from './features/layout/useAppMenu'
import { MembersPanel } from './features/members/MembersPanel'
import { ModelsPanel } from './features/models/ModelsPanel'
import { MyInvitations } from './features/organizations/MyInvitations'
import { NoOrganizationScreen } from './features/organizations/NoOrganizationScreen'
import { OrganizationSettings } from './features/organizations/OrganizationSettings'
import { OrganizationSwitcher } from './features/organizations/OrganizationSwitcher'
import { SuspendedOrganization } from './features/organizations/SuspendedOrganization'
import { useOrganizations } from './features/organizations/useOrganizations'
import { SpendingPanel } from './features/spending/SpendingPanel'
import { SupportBanner } from './features/support/SupportBanner'
import { SupportPanel } from './features/support/SupportPanel'
import { StopRunBox } from './features/workflows/StopRunBox'
import type {
  ActiveOrganization,
  DriveCallbackResult,
  PluggableApplication,
  Permission,
  User,
} from './lib/api'
import { OpenMyDriveProvider } from './lib/driveNavigation'
import { type Destination, ForgeNavigationProvider, type MenuScreen } from './lib/forgeNavigation'
import { SaveAsMethodProvider } from './lib/methodNavigation'
import { errorMessage, messageFor } from './lib/errors'
import { AUTHORIZATION_WINDOW } from './features/workflows/useGoogleAuthorization'
import type { PersonalAuthorization } from './lib/personalSources'
import {
  ResultExportAllowed,
  ResultFilesAllowed,
  mayDownloadFiles,
  mayExportResults,
} from './features/files/allowed'
import { LeaveGuardProvider, type LeaveReason, useLeaveGuardScope } from './lib/leaveGuard'

export default function App() {
  const [exportReturn] = useState(readExportReturn)
  useEffect(() => {
    const url = new URL(window.location.href)
    const given = RETURN_PARAMS.filter((name) => url.searchParams.has(name))
    if (exportReturn !== null || given.length === 0) return
    for (const name of given) url.searchParams.delete(name)
    window.history.replaceState(window.history.state, '', url)
  }, [exportReturn])
  if (exportReturn !== null) return <ExportReturn {...exportReturn} />
  return (
    <AuthProvider>
      <Root />
    </AuthProvider>
  )
}

type ReturnParam = 'drive_export' | 'drive' | 'tool_server' | PersonalAuthorization
const RETURN_PARAMS: readonly ReturnParam[] = [
  'drive_export',
  'mail',
  'calendar',
  'mail_sending',
  'tool_server',
]
const GIVEN: Readonly<Record<ReturnParam, string>> = {
  drive_export:
    "L'autorisation est donnée : l'envoi reprend dans Forge. Vous pouvez fermer cette fenêtre.",
  drive: 'Votre Drive est connecté. Vous pouvez fermer cette fenêtre.',
  mail: 'La lecture de vos courriels est autorisée. Vous pouvez fermer cette fenêtre.',
  calendar: 'La lecture de votre agenda est autorisée. Vous pouvez fermer cette fenêtre.',
  mail_sending: "L'envoi depuis votre Gmail est autorisé. Vous pouvez fermer cette fenêtre.",
  tool_server: 'Votre compte est connecté. Vous pouvez fermer cette fenêtre.',
}

/**
 * Spec 022 (FR-17): back from Google in the window that Forge opened for the authorization to
 * send, `?drive_export=<result>`, or to read (`mail`, `calendar`). That window has nothing else to show: the page that opened it
 * reads the authorization again by itself. Out of such a window, the value is dropped from the
 * address and the application shows as usual. Only `connected` is read; any other value is a
 * failure, said without its reason.
 */
function readExportReturn(): { result: 'connected' | 'failed'; param: ReturnParam } | null {
  const params = new URLSearchParams(window.location.search)
  // `drive` also comes back to « Mon Drive », in the page itself: only the name of the window tells.
  const names = window.name === AUTHORIZATION_WINDOW ? [...RETURN_PARAMS, 'drive' as const] : RETURN_PARAMS
  const param = names.findLast((name) => params.has(name))
  // Many publishers cut the window from the page that opened it (COOP): it must still be told.
  if (param === undefined || (!window.opener && param !== 'tool_server')) return null
  return { result: params.get(param) === 'connected' ? 'connected' : 'failed', param }
}

function ExportReturn({ result, param }: { result: 'connected' | 'failed'; param: ReturnParam }) {
  useLayoutEffect(() => {
    if (result === 'connected') window.close()
  }, [result])
  return (
    <main className="min-h-dvh p-6">
      <p role="status" className="max-w-xl text-pretty">
        {result === 'connected'
          ? GIVEN[param]
          : "L'autorisation n'a pas été donnée. Vous pouvez fermer cette fenêtre et réessayer depuis Forge."}
      </p>
    </main>
  )
}

/** Loading → login page (visitor) → signed-in app. */
function Root() {
  const auth = useAuth()
  switch (auth.status) {
    case 'loading':
      return <Loading />
    case 'error':
      return (
        <Failure message="Impossible de joindre Forge pour le moment." onRetry={auth.retry} />
      )
    case 'visitor':
      return <LoginPage reason={auth.reason} />
    case 'signed_in':
      return (
        <SignedIn
          user={auth.user}
          supportOperator={auth.supportOperator}
          logout={auth.logout}
        />
      )
  }
}

function Loading() {
  return (
    <p role="status" className="p-6 text-muted">
      Chargement…
    </p>
  )
}

function Failure({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-3 p-6">
      <p role="alert" className="text-danger">
        {message}
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="min-h-11 cursor-pointer rounded-full bg-control px-4 font-medium hover:bg-control-hover"
      >
        Réessayer
      </button>
    </div>
  )
}

/** No organization → FR-17 screen; otherwise the organization's shell. */
function SignedIn({ user, supportOperator, logout }: AccountProps) {
  const { state, switchTo, refresh } = useOrganizations()
  const { result: driveResult, clear: clearDriveResult } = useDriveResult()
  const [announcement, setAnnouncement] = useState('')
  const account = <Account user={user} supportOperator={supportOperator} logout={logout} />
  // An organization left or joined takes away what had the focus: it goes to the title shown now.
  const before = useRef(state)
  useLayoutEffect(() => {
    const was = before.current
    before.current = state
    if (was === state || was.status === 'loading' || document.activeElement !== document.body) return
    document.querySelector('h1')?.focus()
  }, [state])

  switch (state.status) {
    case 'loading':
      return (
        <BareFrame account={account}>
          <Loading />
        </BareFrame>
      )
    case 'error':
      return (
        <BareFrame account={account}>
          <Failure message={messageFor(state.code)} onRetry={() => refresh()} />
        </BareFrame>
      )
    case 'none':
      return (
        <BareFrame account={account}>
          <NoOrganizationScreen onChanged={refresh} />
          <RemainingDrive result={driveResult} onAction={clearDriveResult} />
        </BareFrame>
      )
    case 'ready':
    case 'suspended': {
      const activeId = state.status === 'ready' ? state.active.id : state.organization.id
      return (
        <AppFrame
          switcher={
            <OrganizationSwitcher
              organizations={state.organizations}
              activeId={activeId}
              onSwitch={(id) => {
                clearDriveResult()
                setAnnouncement('')
                switchTo(id)
              }}
              disabled={state.switching}
            />
          }
          account={account}
        >
          <p aria-live="polite" className="sr-only">
            {announcement}
          </p>
          <div className="max-h-2/5 shrink-0 overflow-y-auto border-b border-line px-4 py-4 empty:hidden split:px-7">
            <MyInvitations hideWhenEmpty onAccepted={() => refresh()} />
          </div>
          {state.status === 'ready' ? (
            <OrganizationShell
              key={activeId}
              organization={state.active}
              currentUser={user}
              onChanged={() => refresh()}
              driveResult={driveResult}
              onDriveResultSeen={clearDriveResult}
            />
          ) : (
            <SuspendedOrganization
              key={activeId}
              organization={state.organization}
              onCancelled={() => {
                setAnnouncement('La suppression est annulée.')
                refresh()
              }}
              onChanged={() => refresh()}
            >
              {/* Nobody to turn to: a Drive connection can still be disconnected (006, FR-9). */}
              {state.organizations.every((o) => o.deletion !== null) && (
                <RemainingDrive result={driveResult} onAction={clearDriveResult} />
              )}
            </SuspendedOrganization>
          )}
        </AppFrame>
      )
    }
  }
}

/** Signed in without an active organization: no menu, only the user and « Déconnexion ». */
function BareFrame({ account, children }: { account: ReactNode; children: ReactNode }) {
  return (
    <div className="min-h-dvh">
      <header className="theme-dark flex flex-wrap items-center justify-between gap-x-6 gap-y-2 bg-menu px-4 py-3 text-ink split:px-7">
        <Brand />
        {account}
      </header>
      {children}
    </div>
  )
}

/** Whether « Mon Drive » has something for me: I may connect, or I have a connection left. */
function hasDrive({ state, hasPersonal }: MyDrive): boolean {
  if (hasPersonal) return true
  if (state.status !== 'ready') return false
  return state.connection.can_connect || state.connection.state !== 'not_connected'
}

/** Spec 053: connected or not, for the choice of a file proposes to connect. */
function mayUseDrive(
  { permissions }: Pick<ActiveOrganization, 'permissions'>,
  { state }: MyDrive,
): boolean {
  return (
    permissions.includes('attachments:add') &&
    permissions.includes('drive:connect') &&
    state.status === 'ready' &&
    state.connection.drive_available
  )
}

/** Without any organization, a Drive connection can still be disconnected (spec 006, FR-9). */
function RemainingDrive({
  result,
  onAction,
}: {
  result: DriveCallbackResult | null
  onAction: () => void
}) {
  const drive = useDriveConnection()
  if (!hasDrive(drive)) return null
  return (
    <div className="mx-auto max-w-2xl p-6">
      <MyDrivePanel drive={drive} result={result} onAction={onAction} />
    </div>
  )
}

interface AccountProps {
  user: User
  supportOperator: boolean
  logout: () => Promise<void>
}

function Account({ user, supportOperator, logout }: AccountProps) {
  const [error, setError] = useState<string | null>(null)
  const [isSupportOpen, setSupportOpen] = useState(false)
  const onLogout = () => {
    setError(null)
    logout().catch((err: unknown) => setError(errorMessage(err)))
  }

  return (
    <div className="text-[0.9375rem]">
      <div className="flex items-center justify-between gap-2 pl-3">
        <span className="min-w-0 truncate font-medium">{user.name}</span>
        <button
          type="button"
          onClick={onLogout}
          className="min-h-11 cursor-pointer rounded-lg px-3 text-sm underline underline-offset-3 hover:bg-control"
        >
          Déconnexion
        </button>
      </div>
      {/* Spec 031: over the screen, which stays as it is; with or without an organization. */}
      {supportOperator && (
        <button
          type="button"
          aria-haspopup="dialog"
          onClick={() => setSupportOpen(true)}
          className="min-h-11 cursor-pointer rounded-lg px-3 text-sm underline underline-offset-3 hover:bg-control"
        >
          Support
        </button>
      )}
      {isSupportOpen && <SupportPanel onClose={() => setSupportOpen(false)} />}
      {error !== null && (
        <p role="alert" className="px-3 pt-1 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}

type TabId =
  | 'chat'
  | 'history'
  | 'agents'
  | 'knowledge-bases'
  | 'applications'
  | 'drive'
  | 'browsers'
  | 'spending'
  | 'members'
  | 'audit'
  | 'tool-servers'
  | 'data-sources'
  | 'models'
  | 'organization'

/** The screens with their own header; the others have their name in the menu (spec 046, FR-1). */
const OWN_HEADER: ReadonlySet<TabId> = new Set(['chat', 'agents', 'spending'])

interface Tab {
  id: TabId
  label: string
  icon: IconName
  permission: Permission | null
}

/**
 * Tabs of the shell; `permission` hides the tab without it (FR-44: the server stays the authority).
 * First what everybody comes for, then, under « Réglages », all the rest (spec 050, FR-4).
 */
const MAIN_TABS: readonly Tab[] = [
  { id: 'chat', label: 'Nouvelle discussion', icon: 'chat', permission: null },
  // Spec 009 (T023): whoever may create agents; a Guest only uses them, in the chat.
  { id: 'agents', label: SCREEN_LABELS.agents, icon: 'agents', permission: 'configured_agents:create' },
  // Spec 004 (FR-68, AC-82): whoever may use knowledge bases; a Guest does not see it.
  {
    id: 'knowledge-bases',
    label: SCREEN_LABELS.knowledge_bases,
    icon: 'bases',
    permission: 'knowledge_bases:use',
  },
  // Spec 051: not for a Guest, who only uses the assistants shared with them.
  { id: 'applications', label: 'Applications', icon: 'applications', permission: 'agents:use' },
  { id: 'history', label: SCREEN_LABELS.history, icon: 'history', permission: 'conversations:manage_own' },
]
const SETTINGS_TABS: readonly Tab[] = [
  // Spec 006 (FR-59): my own Drive; also shown without the permission when a connection is left.
  { id: 'drive', label: SCREEN_LABELS.drive, icon: 'drive', permission: 'drive:connect' },
  // Spec 042 (FR-18): hidden while the organization has not allowed the copilot.
  { id: 'browsers', label: SCREEN_LABELS.browsers, icon: 'browser', permission: 'copilot:use' },
  // Spec 013 (FR-17): my own spending, for everyone; those who manage the limits see them there.
  { id: 'spending', label: SCREEN_LABELS.spending, icon: 'spending', permission: 'spending:read_own' },
  { id: 'members', label: SCREEN_LABELS.members, icon: 'members', permission: 'members:read' },
  { id: 'tool-servers', label: SCREEN_LABELS.tool_servers, icon: 'servers', permission: 'tool_servers:manage' },
  { id: 'data-sources', label: SCREEN_LABELS.data_sources, icon: 'data', permission: 'data_sources:manage' },
  { id: 'audit', label: SCREEN_LABELS.audit, icon: 'journal', permission: 'audit:read' },
  // FR-31: the Models screen, for whoever may manage the organization's models.
  { id: 'models', label: SCREEN_LABELS.models, icon: 'models', permission: 'models:manage' },
  { id: 'organization', label: SCREEN_LABELS.organization, icon: 'organization', permission: null },
]

const MENU_ENTRY =
  'flex min-h-11 w-full cursor-pointer items-center gap-2.75 rounded-lg px-3 text-left wide:pointer-fine:min-h-9'

/** What a tab opens with, besides itself. */
interface Visit {
  tab: TabId
  /** « Nouvelle discussion » from a discussion: another number, another one. */
  fresh?: number
  /** « Discuter » (spec 009): the agent that the chat opens with. */
  agentId?: string
  /** The external server that it asks (spec 057). */
  serverId?: string
  conversationId?: string | null
  /** What the agents open with: a Mission to keep (spec 039), or what « Forge » opens (spec 040). */
  agents?: AgentsStart
  knowledgeBaseId?: string
  /** The application to plug in with a key (spec 055). */
  plug?: PluggableApplication
}

const TAB_OF: Readonly<Record<MenuScreen, TabId>> = {
  history: 'history',
  agents: 'agents',
  knowledge_bases: 'knowledge-bases',
  drive: 'drive',
  browsers: 'browsers',
  spending: 'spending',
  members: 'members',
  tool_servers: 'tool-servers',
  data_sources: 'data-sources',
  audit: 'audit',
  models: 'models',
  organization: 'organization',
}

/** Where an action of a discussion with « Forge » is done (spec 040). */
function visitOf(destination: Destination): Visit {
  switch (destination.to) {
    case 'screen':
      return { tab: TAB_OF[destination.screen] }
    case 'assistant':
      return { tab: 'chat', agentId: destination.id }
    case 'item': {
      const { kind, id, knowledgeBaseId } = destination
      if (kind === 'conversation') return { tab: 'chat', conversationId: id }
      if (kind !== 'document') return { tab: 'agents', agents: { to: 'item', id } }
      return { tab: 'knowledge-bases', knowledgeBaseId: knowledgeBaseId ?? undefined }
    }
    default:
      return { tab: 'agents', agents: destination }
  }
}

/**
 * Everything that belongs to the active organization. Keyed by its id in the parent: switching
 * organization remounts it, so no state (conversation, member list) passes from one to the other.
 * Another tab unmounts the current one: while an upload is on its way in it, an agent is not saved
 * (spec 009), or a workflow is at work (spec 018), the change is confirmed first (T083). Back from
 * Google (`driveResult`), « Mon Drive » is open with its result.
 */
function OrganizationShell({
  organization,
  currentUser,
  onChanged,
  driveResult,
  onDriveResultSeen,
}: {
  organization: ActiveOrganization
  currentUser: User
  onChanged: () => void
  driveResult: DriveCallbackResult | null
  onDriveResultSeen: () => void
}) {
  const [selected, setSelected] = useState<TabId>(driveResult === null ? 'chat' : 'drive')
  const drive = useDriveConnection()
  const isOffered = (t: Tab) =>
    t.permission === null ||
    (organization.permissions.includes(t.permission) &&
      (t.id !== 'browsers' || organization.copilot_access !== 'off')) ||
    // Kept while it is open: the last connection of a Guest may just have been disconnected.
    (t.id === 'drive' && (selected === 'drive' || hasDrive(drive)))
  const mainTabs = MAIN_TABS.filter(isOffered)
  const settingsTabs = SETTINGS_TABS.filter(isOffered)
  const tabs = [...mainTabs, ...settingsTabs]
  const current = tabs.some((t) => t.id === selected) ? selected : 'chat'
  const isSetting = (id: TabId) => settingsTabs.some((t) => t.id === id)
  /** « Réglages »; open on arrival when the screen shown is one of them. */
  const hasCompanyData = useCompanyData(organization, current === 'chat')
  const [settingsOpen, setSettingsOpen] = useState(driveResult !== null)
  const settingsButton = useRef<HTMLButtonElement>(null)
  const [draftMemory] = useState(createDraftMemory)
  /** T083: the tab asked for while leaving the current one would lose something, and what. */
  const [pending, setPending] = useState<{ visit: Visit; reason: LeaveReason } | null>(null)
  /** What the tab shown was opened with. */
  const [visited, setVisited] = useState<Visit>({ tab: current })
  const openedHistory = visited.conversationId ?? null
  const openedId = current === 'chat' ? openedHistory : null
  const [historyVersion, setHistoryVersion] = useState(0)
  const onConversationChanged = useCallback(() => setHistoryVersion((version) => version + 1), [])
  const recent = useRecent(
    organization.id,
    organization.permissions.includes('conversations:manage_own'),
    historyVersion,
  )
  // `visited` is another one at each change of screen.
  const moment = useMemo(() => ({ visited, historyVersion }), [visited, historyVersion])
  const hasActivity = organization.permissions.includes('agents:use')
  const panel = useActivityPanel()
  const isPanelShown = hasActivity && current === 'chat' && panel.open
  const { activity, see, read: readActivity } = useActivity(
    organization.id,
    hasActivity,
    moment,
    isPanelShown,
  )
  const activityToggle = hasActivity
    ? {
        open: panel.open,
        count: toValidate(activity),
        toggle: panel.toggle,
        buttonRef: panel.buttonRef,
      }
    : null
  /** Spec 031: a decision about the support access, taken in the settings or in the banner. */
  const [supportVersion, setSupportVersion] = useState(0)
  const onSupportDecided = useCallback(() => setSupportVersion((version) => version + 1), [])
  const guard = useLeaveGuardScope()
  // The run is over, or waits: leaving stops nothing any more.
  if (pending?.reason === 'run' && guard.reason !== 'run') setPending(null)
  const menu = useAppMenu()
  const tabRefs = useRef(new Map<TabId, HTMLButtonElement>())
  const baseId = useId()
  const tabId = (id: TabId) => `${baseId}-tab-${id}`
  const panelId = (id: TabId) => `${baseId}-panel-${id}`

  /** In a closed menu (phone), a tab cannot take the focus: the button of the menu does. */
  const focusTab = (id: TabId) => {
    const tab = tabRefs.current.get(id) ?? settingsButton.current
    tab?.focus()
    if (document.activeElement !== tab) menu?.focusButton()
  }

  const show = (visit: Visit) => {
    const id = visit.tab
    setPending(null)
    setVisited(visit)
    if (id === 'drive') void drive.reload() // may have changed since: refused by Google (FR-8)
    else onDriveResultSeen()
    setSelected(id)
    // Its entry must be there to take the focus.
    if (isSetting(id)) flushSync(() => setSettingsOpen(true))
    focusTab(id)
  }

  const stay = () => {
    setPending(null)
    focusTab(current)
  }

  const leaveFor = (visit: Visit) => {
    if (guard.reason !== null) {
      setPending({ visit, reason: guard.reason })
      menu?.close() // the question is asked on the screen, behind the open menu
    } else show(visit)
  }
  const select = (id: TabId) => {
    // Once more the same entry: back to its first screen, as from a form opened there.
    leaveFor(id === current ? { tab: id, fresh: (visited.fresh ?? 0) + 1 } : { tab: id })
  }
  /** Even from the chat: a file on its way there would be lost (spec 016, FR-12). */
  const openRecent = (id: string) => {
    if (id !== openedId) leaveFor({ tab: 'chat', conversationId: id })
    menu?.close()
  }
  /** From « Applications »: a new discussion, on what was chosen there (spec 051). */
  const startChat = ({ files = [], picking, serverId }: Wish) => {
    draftMemory.giveFiles(files)
    if (picking !== undefined) draftMemory.askPicking(picking)
    draftMemory.arriveAt('field')
    show({
      tab: 'chat',
      agentId: serverId === undefined ? FORGE_AGENT : 'assistant',
      serverId,
      fresh: (visited.fresh ?? 0) + 1,
    })
  }
  const leave = () => {
    if (pending !== null) show(pending.visit)
  }

  // WAI-ARIA tabs pattern, vertical: up, down, Home and End move and select (automatic activation).
  const onKeyDown = (e: KeyboardEvent, among: readonly Tab[]) => {
    const index = among.findIndex((t) => tabRefs.current.get(t.id) === e.target)
    const last = among.length - 1
    const next =
      e.key === 'ArrowDown'
        ? index === last
          ? 0
          : index + 1
        : e.key === 'ArrowUp'
          ? index <= 0
            ? last
            : index - 1
          : e.key === 'Home'
            ? 0
            : e.key === 'End'
              ? last
              : null
    if (next === null) return
    e.preventDefault()
    select(among[next].id)
  }

  const tabList = (label: string, among: readonly Tab[], id?: string) => {
    // One entry of each list is in the Tab order: the one shown, or the first.
    const reached = among.some((t) => t.id === current) ? current : among[0].id
    return (
      <div
        id={id}
        role="tablist"
        aria-label={label}
        aria-orientation="vertical"
        onKeyDown={(e) => onKeyDown(e, among)}
        className="flex flex-col gap-0.5"
      >
        {among.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              if (el === null) tabRefs.current.delete(t.id)
              else tabRefs.current.set(t.id, el)
            }}
            type="button"
            role="tab"
            id={tabId(t.id)}
            aria-selected={t.id === current}
            aria-controls={t.id === current ? panelId(t.id) : undefined}
            tabIndex={t.id === reached ? 0 : -1}
            onClick={() => {
              select(t.id)
              menu?.close()
            }}
            className={`${MENU_ENTRY} ${
              t.id === current ? 'bg-control font-semibold' : 'hover:bg-control/50'
            }`}
          >
            <Icon name={t.icon} className="size-4.5" />
            {t.label}
          </button>
        ))}
      </div>
    )
  }
  const settingsId = `${baseId}-settings`

  return (
    <>
      {menu?.sections != null &&
        createPortal(
          <>
            {/* Shown below the sections, read before them: Tab goes from a section to its content. */}
            <div className="order-last empty:hidden">
              <RecentConversations
                entries={recent}
                openedId={openedId}
                runningId={activity.running?.conversation_id}
                onOpen={openRecent}
              />
            </div>
            <div className="flex flex-col gap-0.5">
              {tabList("Sections de l'organisation", mainTabs)}
              <button
                ref={settingsButton}
                type="button"
                aria-expanded={settingsOpen}
                aria-controls={settingsOpen ? settingsId : undefined}
                onClick={() => setSettingsOpen(!settingsOpen)}
                className={`${MENU_ENTRY} hover:bg-control/50`}
              >
                <Icon name="settings" className="size-4.5" />
                Réglages
                <Icon name="down" className={settingsOpen ? 'ml-auto size-4' : 'ml-auto size-4 -rotate-90'} />
              </button>
              {settingsOpen && tabList('Réglages', settingsTabs, settingsId)}
            </div>
          </>,
          menu.sections,
        )}
      {organization.support_available && organization.permissions.includes('support:read') && (
        <SupportBanner
          organization={organization}
          version={supportVersion}
          onStopped={onSupportDecided}
        />
      )}
      <MissionNotice
        activity={activity}
        openedId={openedId}
        onOpen={openRecent}
        onSeen={see}
        isSaid={isPanelShown}
      />
      {current === 'chat' && (
        // The chat has its own header: the agent and the conversation.
        <h1 tabIndex={-1} className="sr-only">
          {organization.name}
        </h1>
      )}
      {!OWN_HEADER.has(current) && (
        <PageHeader>
          <PageTitle
            title={tabs.find((t) => t.id === current)?.label ?? ''}
            organization={organization.name}
          />
        </PageHeader>
      )}
      {pending !== null &&
        (current === 'agents' ? (
          <div className="shrink-0 border-b border-line px-4 py-4 split:px-7">
            {pending.reason === 'run' ? (
              <StopRunBox onStay={stay} onLeave={leave} />
            ) : (
              <UnsavedAgentBox onStay={stay} onLeave={leave} />
            )}
          </div>
        ) : (
          <div className="shrink-0 px-4 pt-4 split:px-7">
            <LeaveUploadsDialog onStay={stay} onLeave={leave} />
          </div>
        ))}
      <div
        role="tabpanel"
        id={panelId(current)}
        aria-label={tabs.find((t) => t.id === current)?.label}
        tabIndex={0}
        className={`min-h-0 flex-1 -outline-offset-2 ${
          OWN_HEADER.has(current)
            ? ''
            : // `relative`: what they position (hidden labels) must scroll with them, not with the page.
              'relative overflow-y-auto p-4 *:mx-auto *:max-w-5xl split:p-7'
        }`}
      >
        <ResultFilesAllowed value={mayDownloadFiles(organization)}>
        <ResultExportAllowed value={mayExportResults(organization)}>
        <PublicDataAllowed value={mayUsePublicData(organization)}>
        <DriveFilesAllowed value={mayUseDrive(organization, drive)}>
        <CompanyDataAllowed value={hasCompanyData}>
        <LeaveGuardProvider value={guard.report}>
          <OpenMyDriveProvider value={() => select('drive')}>
            {current === 'chat' && (
              <DraftMemoryContext value={draftMemory}>
              <ConversationChangedContext value={onConversationChanged}>
                <SaveAsMethodProvider
                  value={
                    tabs.some((t) => t.id === 'agents') &&
                    organization.permissions.includes('workflows:use')
                      ? (missionId) =>
                          leaveFor({ tab: 'agents', agents: { to: 'keep', missionId } })
                      : null
                  }
                >
                  <ForgeNavigationProvider
                    value={{
                      offers: (screen) => tabs.some((t) => t.id === TAB_OF[screen]),
                      open: (destination) => leaveFor(visitOf(destination)),
                      openApplications: tabs.some((t) => t.id === 'applications')
                        ? () => leaveFor({ tab: 'applications' })
                        : undefined,
                    }}
                  >
                    <ActivityToggleContext value={activityToggle}>
                    {/* The sources of an answer take the place of the panel. */}
                    <div className="flex h-full split:has-data-source:*:data-activity:hidden">
                    <div inert={isPanelShown && !panel.isWide} className="min-w-0 flex-1">
                    <ChatPanel
                      key={`${visited.agentId ?? 'chat'} ${visited.fresh ?? 0}`}
                      orgId={organization.id}
                      permissions={organization.permissions}
                      initialAgent={visited.agentId}
                      initialServer={visited.serverId}
                      initialConversationId={openedHistory}
                      onNewConversation={() => setVisited({ tab: 'chat' })}
                      forgeHome={organization.forge_home}
                    />
                    </div>
                    {isPanelShown && (
                      <ActivityPanel
                        orgId={organization.id}
                        activity={activity}
                        isOver={!panel.isWide}
                        onClose={panel.close}
                        onConversation={(id) => {
                          // Already there: the focus must not be lost with the panel.
                          if (id === openedId && !panel.isWide) panel.close()
                          else panel.leave()
                          openRecent(id)
                        }}
                        onWorkflow={(id) => {
                          panel.leave()
                          leaveFor({ tab: 'agents', agents: { to: 'item', id } })
                        }}
                        onChanged={readActivity}
                      />
                    )}
                    </div>
                    </ActivityToggleContext>
                  </ForgeNavigationProvider>
                </SaveAsMethodProvider>
              </ConversationChangedContext>
              </DraftMemoryContext>
            )}
            {current === 'history' && (
              <HistoryPanel
                orgId={organization.id}
                onOpen={(id) => show({ tab: 'chat', conversationId: id })}
                onChanged={onConversationChanged}
              />
            )}
            {current === 'agents' && (
              <AgentsPanel
                key={visited.fresh}
                organization={organization}
                currentUser={currentUser}
                onChat={(agentId) => show({ tab: 'chat', agentId })}
                onConversation={(id) => {
                  onConversationChanged()
                  show({ tab: 'chat', conversationId: id })
                }}
                start={visited.agents}
              />
            )}
            {current === 'applications' && (
              <ApplicationsPanel
                orgId={organization.id}
                onChat={startChat}
                onScreen={(screen) => leaveFor({ tab: TAB_OF[screen] })}
                onPlug={(plug) => leaveFor({ tab: 'tool-servers', plug })}
              />
            )}
            {current === 'knowledge-bases' && (
              <KnowledgeBasesPanel
                key={visited.fresh}
                organization={organization}
                currentUser={{ id: currentUser.id, email: currentUser.email }}
                initialBaseId={visited.knowledgeBaseId}
              />
            )}
          </OpenMyDriveProvider>
          {current === 'drive' && (
            <>
              <MyDrivePanel drive={drive} result={driveResult} onAction={onDriveResultSeen} />
              {organization.mail_sending !== 'off' &&
                organization.permissions.includes('mail:send') && (
                  <MyEmailRules orgId={organization.id} />
                )}
            </>
          )}
          {current === 'browsers' && <MyBrowsers />}
          {current === 'spending' && <SpendingPanel organization={organization} />}
          {current === 'members' && (
            <MembersPanel
              organization={organization}
              currentUserId={currentUser.id}
              onOwnRoleChanged={onChanged}
            />
          )}
          {current === 'tool-servers' && <ToolServersPanel orgId={organization.id} plug={visited.plug} />}
          {current === 'data-sources' && (
            <DataSourcesPanel organization={organization} />
          )}
          {current === 'audit' && <AuditLogPanel orgId={organization.id} />}
          {current === 'models' && <ModelsPanel orgId={organization.id} />}
          {current === 'organization' && (
            <OrganizationSettings
              organization={organization}
              onChanged={onChanged}
              supportVersion={supportVersion}
              onSupportDecided={onSupportDecided}
            />
          )}
        </LeaveGuardProvider>
        </CompanyDataAllowed>
        </DriveFilesAllowed>
        </PublicDataAllowed>
        </ResultExportAllowed>
        </ResultFilesAllowed>
      </div>
    </>
  )
}
