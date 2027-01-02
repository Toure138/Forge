import { useState } from 'react'
import {
  createToolServer, updateToolServer, deleteToolServer, replaceToolServerSecret,
  clearToolServerSecret, refreshToolServer, setToolServerTool, removeToolServerConnection, listToolServers,
  type PluggableApplication, type ToolServerAdmin,
} from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { intoView } from '../layout/intoView'
import {
  BUTTON, CONFIRM_DANGER, MAIN_BUTTON, QUIET_DANGER, SMALL_BUTTON, SMALL_FIELD,
} from '../agents/styles'
import { AuthorizeAt } from '../applications/Authorize'
import { Icon } from '../layout/Icon'
import { DiscoveryCatalogue } from './DiscoveryCatalogue'
import { FirstTools } from './FirstTools'
import { RegistryCatalogue, State } from './RegistryCatalogue'
import { count } from './serverWords'
import { serverAuthorization } from './serverAuthorization'
import { firstTools } from './startingTools'
import { ToolList } from './ToolList'
import { type ServerStart, ToolServerForm } from './ToolServerForm'
import { useToolServers } from './useToolServers'

type Run = ReturnType<typeof useToolServers>['run']

const FAILED = {
  unauthorized: 'Le serveur refuse le secret.',
  unreachable: 'Le serveur ne répond pas.',
  incompatible: "Le serveur ne parle pas une version de MCP que Forge connaît.",
} as const

/** What its last real test said (spec 054, FR-11, FR-12). */
function tested({ test, tested_at, resource_count, prompt_count }: ToolServerAdmin): string {
  if (test === null || tested_at === null) return 'Pas encore testé.'
  const at = `le ${formatDateTime(tested_at)}`
  if (test !== 'connected') return `${FAILED[test]} Essai ${at}.`
  const others = [
    resource_count ? count(resource_count, 'ressource', 'ressources') : null,
    prompt_count ? count(prompt_count, 'modèle de consigne', 'modèles de consigne') : null,
  ].filter((one) => one !== null)
  const more = others.length === 0 ? '' : ` Il annonce aussi ${others.join(' et ')}, que Forge n'emploie pas.`
  return `Essai réussi ${at}.${more}`
}

function origin({ registry }: ToolServerAdmin): { text: string; isWarning: boolean } | null {
  if (registry === null) return null
  const { name, version_added, version, withdrawn } = registry
  if (withdrawn) return { text: `Retiré du registre MCP : ${name}`, isWarning: true }
  const isNewer = version !== null && version !== version_added
  return {
    text: `Registre MCP : ${name}, version ${version_added ?? version}${isNewer ? ` (aujourd'hui : ${version})` : ''}`,
    isWarning: false,
  }
}

function ServerCard({ orgId, server, busy, available, run }: {
  orgId: string; server: ToolServerAdmin; busy: boolean; available: boolean; run: Run
}) {
  const [edit, setEdit] = useState(false)
  const [secret, setSecret] = useState('')
  const [deleting, setDeleting] = useState(false)
  const id = server.id
  const from = origin(server)
  const open = server.tools.filter((tool) => tool.open).length
  const starters = firstTools(server)
  /** Until the person says otherwise: open when a tool is waiting for a decision. */
  const [shown, setShown] = useState<boolean | null>(null)
  const toolsShown = shown ?? (server.tools.some((tool) => tool.changed) || (open === 0 && server.tools.length > 0 && starters.length === 0))
  const byPerson = server.sign_in === 'person'
  const isConnected = server.connection === 'connected'
  return <section aria-label={server.name} className="space-y-4 rounded-xl border border-line p-4">
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold wrap-anywhere">{server.name}</h2>
        <State state={server.state} />
      </div>
      <p className="text-sm break-all text-muted">{server.url}</p>
      <p className="text-sm">{server.level === 'confidential' ? 'Confidentiel' : 'Standard'}
        {' · '}<span>{byPerson ? 'Chacun avec son compte' : server.secret_set ? 'Secret enregistré' : 'Aucun secret enregistré'}</span></p>
      <p className="text-sm text-pretty text-muted">{tested(server)}</p>
      {from !== null && <p className={`text-sm wrap-anywhere ${from.isWarning ? 'text-warn' : 'text-muted'}`}>{from.text}</p>}
      {!server.host_allowed && <p role="status" className="text-sm text-warn">Hôte non autorisé.</p>}
    </div>
    <div className="flex flex-wrap items-center gap-2">
      {byPerson && !isConnected && available && server.host_allowed && !server.disabled &&
        <AuthorizeAt name={server.name} state={server.connection === 'reconnect' ? 'reconnect' : 'to_connect'}
          authorization={serverAuthorization(orgId, id, async () =>
            (await listToolServers(orgId)).servers.some((one) => one.id === id && one.connection === 'connected'))}
          onReload={() => void run(() => refreshToolServer(orgId, id))} />}
      <button type="button" className={SMALL_BUTTON} disabled={busy || !available || !server.host_allowed || (byPerson && !isConnected)}
        onClick={() => void run(() => refreshToolServer(orgId, id))}>Tester<span className="sr-only"> {server.name}</span></button>
      <button type="button" className={SMALL_BUTTON} disabled={busy} onClick={() => setEdit(!edit)}>Modifier<span className="sr-only"> {server.name}</span></button>
      <button type="button" className={SMALL_BUTTON} disabled={busy}
        onClick={() => void run(() => updateToolServer(orgId, id, { disabled: !server.disabled }))}>
        {server.disabled ? 'Réactiver' : 'Désactiver'}<span className="sr-only"> {server.name}</span></button>
      {byPerson && isConnected && <button type="button" className={SMALL_BUTTON} disabled={busy}
        onClick={() => void run(() => removeToolServerConnection(orgId, id))}>Se déconnecter<span className="sr-only"> : {server.name}</span></button>}
      <button type="button" className={QUIET_DANGER} disabled={busy} onClick={() => setDeleting(true)}>Supprimer<span className="sr-only"> {server.name}</span></button>
    </div>
    {starters.length > 0 && !server.disabled && server.host_allowed && available &&
      <FirstTools tools={starters} serverName={server.name} disabled={busy}
        onOpen={() => void run(async () => {
          for (const { name, fingerprint } of starters) {
            await setToolServerTool(orgId, id, name, { open: true, kind: 'action', fingerprint })
          }
        })} />}
    {edit && <ToolServerForm server={server} busy={busy} onCancel={() => setEdit(false)}
      onSave={async ({ name, url, level }) => {
        const ok = await run(() => updateToolServer(orgId, id, byPerson ? { name, level } : { name, url, level }))
        if (ok) setEdit(false)
        return ok
      }} />}
    {deleting && <div ref={intoView} role="group" aria-label="Confirmer la suppression" className="space-y-2">
      <p>{byPerson ? 'Supprimer ce serveur et la connexion de chacun ?' : 'Supprimer ce serveur et son secret ?'}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={CONFIRM_DANGER} disabled={busy} onClick={() => void run(() => deleteToolServer(orgId, id))}>Confirmer la suppression</button>
        <button type="button" className={SMALL_BUTTON} onClick={() => setDeleting(false)}>Annuler</button>
      </div>
    </div>}
    {byPerson ? server.scopes.length > 0 && <details>
      <summary className="w-fit cursor-pointer py-1 text-sm underline pointer-coarse:py-3">Droits demandés à chacun</summary>
      <p className="text-sm wrap-anywhere text-muted">{server.scopes.join(', ')}</p>
    </details> : <details open={server.state === 'expired' || undefined}>
      <summary className="w-fit cursor-pointer py-1 text-sm underline pointer-coarse:py-3">Changer le secret</summary>
      <form className="flex flex-wrap items-end gap-2 pt-2" onSubmit={(e) => {
        e.preventDefault()
        if (secret) void run(() => replaceToolServerSecret(orgId, id, secret)).then((ok) => { if (ok) setSecret('') })
      }}>
        <label className="block min-w-48 flex-1 text-sm">Nouveau secret de {server.name}<input className={`${SMALL_FIELD} mt-1 block w-full`} type="password"
          autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
        <button className={SMALL_BUTTON} disabled={busy || !available || !secret}>Remplacer le secret</button>
        {server.secret_set && <button type="button" className={QUIET_DANGER} disabled={busy}
          onClick={() => void run(() => clearToolServerSecret(orgId, id))}>Effacer le secret</button>}
      </form>
    </details>}
    <details open={toolsShown}>
      <summary className="w-fit cursor-pointer py-1 text-sm font-semibold underline pointer-coarse:py-3"
        onClick={(e) => { e.preventDefault(); setShown(!toolsShown) }}>Outils ({open}/20 ouverts)</summary>
      <ToolList server={server} busy={busy} available={available && !server.disabled}
        onSave={(name, setting) => { setShown(true); return run(() => setToolServerTool(orgId, id, name, setting)) }} />
    </details>
  </section>
}

/** `plug`: chosen in « Applications », to add at once (spec 055). */
export function ToolServersPanel({ orgId, plug }: { orgId: string; plug?: PluggableApplication }) {
  const { data, error, code, busy, run } = useToolServers(orgId)
  /** null: closed; else a new server, from the registry or by its address. */
  const [adding, setAdding] = useState<{ start: ServerStart | null } | null>(
    plug === undefined ? null : { start: plug },
  )
  const [searching, setSearching] = useState<'registry' | 'hugging-face' | null>(null)
  const isFull = data !== null && data.servers.length >= data.max_servers
  return <div className="space-y-4">
      {error && <p role="alert" className="text-danger">{error}</p>}
      {busy && <p role="status" className="text-muted">Un instant…</p>}
      {data && !data.available && <p role="status" className="text-warn">Les outils externes ne sont pas disponibles.</p>}
      {data && <>
        <p className="text-sm text-muted wrap-anywhere">Hôtes autorisés : {data.allowed_hosts.join(', ') || 'Aucun'}</p>
        {adding === null && <div className="flex flex-wrap gap-2">
          {data.available && <button type="button" className={MAIN_BUTTON} disabled={busy || isFull}
            onClick={() => setAdding({ start: null })}><Icon name="add" />Ajouter</button>}
          <button type="button" className={BUTTON} onClick={() => setSearching('registry')}>Chercher dans le registre</button>
          <button type="button" className={BUTTON} onClick={() => setSearching('hugging-face')}>Chercher sur Hugging Face</button>
        </div>}
        {searching === 'registry' && <RegistryCatalogue orgId={orgId} onClose={() => setSearching(null)}
          onAdd={({ title, url, name }) => { setSearching(null); setAdding({ start: { name: title, url, registryName: name } }) }} />}
        {searching === 'hugging-face' && <DiscoveryCatalogue orgId={orgId} onClose={() => setSearching(null)}
          onAdd={({ title, url }) => { setSearching(null); setAdding({ start: { name: title, url } }) }} />}
        {adding !== null && data.available && <ToolServerForm key={adding.start?.registryName ?? adding.start?.url ?? adding.start?.name} start={adding.start ?? undefined}
          busy={busy} redirectUri={data.redirect_uri} appNeeded={code === 'tool_server_app_needed'} onCancel={() => setAdding(null)}
          onSave={async (value) => {
            const ok = await run(() => createToolServer(orgId, value))
            if (ok) setAdding(null)
            return ok
          }} />}
        {data.servers.map((server) => <ServerCard key={server.id} orgId={orgId} server={server}
          busy={busy} available={data.available} run={run} />)}
      </>}
      {!data && !busy && error !== null && <button type="button" className={BUTTON} onClick={() => void run()}>Réessayer</button>}
  </div>
}
