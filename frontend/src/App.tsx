import { type KeyboardEvent, type ReactNode, useId, useRef, useState } from 'react'
import { AuditLogPanel } from './features/audit/AuditLogPanel'
import { AuthProvider } from './features/auth/AuthProvider'
import { LoginPage } from './features/auth/LoginPage'
import { useAuth } from './features/auth/useAuth'
import { ChatPanel } from './features/chat/ChatPanel'
import { MyDrivePanel } from './features/drive/MyDrivePanel'
import { type MyDrive, useDriveConnection } from './features/drive/useDriveConnection'
import { useDriveResult } from './features/drive/useDriveResult'
import { KnowledgeBasesPanel } from './features/knowledge-bases/KnowledgeBasesPanel'
import { LeaveUploadsDialog } from './features/knowledge-bases/LeaveUploadsDialog'
import { MembersPanel } from './features/members/MembersPanel'
import { ModelsPanel } from './features/models/ModelsPanel'
import { MyInvitations } from './features/organizations/MyInvitations'
import { NoOrganizationScreen } from './features/organizations/NoOrganizationScreen'
import { OrganizationSettings } from './features/organizations/OrganizationSettings'
import { OrganizationSwitcher } from './features/organizations/OrganizationSwitcher'
import { useOrganizations } from './features/organizations/useOrganizations'
import type { ActiveOrganization, DriveCallbackResult, Permission, User } from './lib/api'
import { OpenMyDriveProvider } from './lib/driveNavigation'
import { errorMessage, messageFor } from './lib/errors'
import { LeaveGuardProvider, useLeaveGuardScope } from './lib/leaveGuard'
import { ROLE_LABELS } from './lib/roles'

export default function App() {
  return (
    <AuthProvider>
      <Root />
    </AuthProvider>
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
      return <SignedIn user={auth.user} logout={auth.logout} />
  }
}

function Loading() {
  return (
    <p role="status" className="p-6 text-slate-500">
      Chargement…
    </p>
  )
}

function Failure({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="space-y-3 p-6">
      <p role="alert" className="text-red-600">
        {message}
      </p>
      <button type="button" onClick={onRetry} className="rounded-lg border px-3 py-1.5">
        Réessayer
      </button>
    </div>
  )
}

/** No organization → FR-17 screen; otherwise the organization's shell. */
function SignedIn({ user, logout }: { user: User; logout: () => Promise<void> }) {
  const { state, switchTo, refresh } = useOrganizations()
  const { result: driveResult, clear: clearDriveResult } = useDriveResult()

  return (
    <div className="mx-auto flex min-h-screen max-w-5xl flex-col">
      <Header user={user} logout={logout}>
        {state.status === 'ready' && (
          <OrganizationSwitcher
            organizations={state.organizations}
            activeId={state.active.id}
            onSwitch={(id) => {
              clearDriveResult()
              switchTo(id)
            }}
            disabled={state.switching}
          />
        )}
      </Header>
      {state.status === 'loading' && <Loading />}
      {state.status === 'error' && (
        <Failure message={messageFor(state.code)} onRetry={() => refresh()} />
      )}
      {state.status === 'none' && (
        <>
          <NoOrganizationScreen onChanged={refresh} />
          <RemainingDrive result={driveResult} onAction={clearDriveResult} />
        </>
      )}
      {state.status === 'ready' && (
        <>
          <div className="px-6 pt-4">
            <MyInvitations hideWhenEmpty onAccepted={() => refresh()} />
          </div>
          <OrganizationShell
            key={state.active.id}
            organization={state.active}
            currentUser={user}
            onChanged={() => refresh()}
            driveResult={driveResult}
            onDriveResultSeen={clearDriveResult}
          />
        </>
      )}
    </div>
  )
}

/** Whether « Mon Drive » has something for me: I may connect, or I have a connection left. */
function hasDrive({ state }: MyDrive): boolean {
  if (state.status !== 'ready') return false
  return state.connection.can_connect || state.connection.state !== 'not_connected'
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
    <div className="p-6">
      <MyDrivePanel drive={drive} result={result} onAction={onAction} />
    </div>
  )
}

function Header({
  user,
  logout,
  children,
}: {
  user: User
  logout: () => Promise<void>
  children: ReactNode
}) {
  const [error, setError] = useState<string | null>(null)
  const onLogout = () => {
    setError(null)
    logout().catch((err: unknown) => setError(errorMessage(err)))
  }

  return (
    <header className="flex flex-wrap items-center gap-4 border-b border-slate-200 px-6 py-3">
      <p className="text-xl font-bold">Forge</p>
      {children}
      <div className="ml-auto flex items-center gap-3 text-sm">
        <span>{user.name}</span>
        <button
          type="button"
          onClick={onLogout}
          className="rounded-lg border border-slate-300 px-3 py-1.5"
        >
          Déconnexion
        </button>
      </div>
      {error !== null && (
        <p role="alert" className="w-full text-sm text-red-600">
          {error}
        </p>
      )}
    </header>
  )
}

type TabId = 'chat' | 'knowledge-bases' | 'drive' | 'members' | 'audit' | 'models' | 'organization'

/** Tabs of the shell; `permission` hides the tab without it (FR-44: the server stays the authority). */
const TABS: readonly { id: TabId; label: string; permission: Permission | null }[] = [
  { id: 'chat', label: 'Chat', permission: null },
  // Spec 004 (FR-68, AC-82): whoever may use knowledge bases; a Guest does not see it.
  { id: 'knowledge-bases', label: 'Bases de connaissances', permission: 'knowledge_bases:use' },
  // Spec 006 (FR-59): my own Drive; also shown without the permission when a connection is left.
  { id: 'drive', label: 'Mon Drive', permission: 'drive:connect' },
  { id: 'members', label: 'Membres', permission: 'members:read' },
  { id: 'audit', label: 'Journal', permission: 'audit:read' },
  // FR-31: the Models screen, for whoever may manage the organization's models.
  { id: 'models', label: 'Modèles', permission: 'models:manage' },
  { id: 'organization', label: 'Organisation', permission: null },
]

/**
 * Everything that belongs to the active organization. Keyed by its id in the parent: switching
 * organization remounts it, so no state (conversation, member list) passes from one to the other.
 * Another tab unmounts the current one: while an upload is on its way in it, the change is
 * confirmed first (T083). Back from Google (`driveResult`), « Mon Drive » is open with its result.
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
  const tabs = TABS.filter(
    (t) =>
      t.permission === null ||
      organization.permissions.includes(t.permission) ||
      // Kept while it is open: the last connection of a Guest may just have been disconnected.
      (t.id === 'drive' && (selected === 'drive' || hasDrive(drive))),
  )
  const current = tabs.some((t) => t.id === selected) ? selected : 'chat'
  /** T083: the tab asked for while an upload is on its way in the current one. */
  const [pending, setPending] = useState<TabId | null>(null)
  const guard = useLeaveGuardScope()
  const tabRefs = useRef(new Map<TabId, HTMLButtonElement>())
  const baseId = useId()
  const tabId = (id: TabId) => `${baseId}-tab-${id}`
  const panelId = (id: TabId) => `${baseId}-panel-${id}`

  const show = (id: TabId) => {
    setPending(null)
    if (id === 'drive') void drive.reload() // may have changed since: refused by Google (FR-8)
    else onDriveResultSeen()
    setSelected(id)
    tabRefs.current.get(id)?.focus()
  }

  const select = (id: TabId) => {
    if (id !== current && guard.blocked) setPending(id)
    else show(id)
  }

  // WAI-ARIA tabs pattern: arrows, Home and End move and select (automatic activation).
  const onKeyDown = (e: KeyboardEvent) => {
    const index = tabs.findIndex((t) => t.id === current)
    const last = tabs.length - 1
    const next =
      e.key === 'ArrowRight'
        ? index === last
          ? 0
          : index + 1
        : e.key === 'ArrowLeft'
          ? index === 0
            ? last
            : index - 1
          : e.key === 'Home'
            ? 0
            : e.key === 'End'
              ? last
              : null
    if (next === null) return
    e.preventDefault()
    select(tabs[next].id)
  }

  return (
    <main className="flex min-h-0 flex-1 flex-col gap-4 p-6">
      <div>
        <h1 className="text-2xl font-bold">{organization.name}</h1>
        <p className="text-sm text-slate-500">Votre rôle : {ROLE_LABELS[organization.role]}</p>
      </div>
      <div
        role="tablist"
        aria-label="Sections de l'organisation"
        onKeyDown={onKeyDown}
        className="flex gap-1 border-b border-slate-200"
      >
        {tabs.map((t) => (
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
            aria-controls={panelId(t.id)}
            tabIndex={t.id === current ? 0 : -1}
            onClick={() => select(t.id)}
            className={`-mb-px border-b-2 px-4 py-2 text-sm ${
              t.id === current
                ? 'border-indigo-600 font-medium text-indigo-700'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {pending !== null && (
        <LeaveUploadsDialog
          onStay={() => {
            setPending(null)
            tabRefs.current.get(current)?.focus()
          }}
          onLeave={() => show(pending)}
        />
      )}
      <div
        role="tabpanel"
        id={panelId(current)}
        aria-labelledby={tabId(current)}
        tabIndex={0}
        className="min-h-0 flex-1 focus:outline-none"
      >
        <LeaveGuardProvider value={guard.report}>
          <OpenMyDriveProvider value={() => select('drive')}>
            {current === 'chat' && (
              <ChatPanel orgId={organization.id} permissions={organization.permissions} />
            )}
            {current === 'knowledge-bases' && (
              <KnowledgeBasesPanel
                organization={organization}
                currentUser={{ id: currentUser.id, email: currentUser.email }}
              />
            )}
          </OpenMyDriveProvider>
          {current === 'drive' && (
            <MyDrivePanel drive={drive} result={driveResult} onAction={onDriveResultSeen} />
          )}
          {current === 'members' && (
            <MembersPanel
              organization={organization}
              currentUserId={currentUser.id}
              onOwnRoleChanged={onChanged}
            />
          )}
          {current === 'audit' && <AuditLogPanel orgId={organization.id} />}
          {current === 'models' && <ModelsPanel orgId={organization.id} />}
          {current === 'organization' && (
            <OrganizationSettings organization={organization} onChanged={onChanged} />
          )}
        </LeaveGuardProvider>
      </div>
    </main>
  )
}
