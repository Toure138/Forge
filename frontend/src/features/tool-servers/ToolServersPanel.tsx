import { useState } from 'react'
import {
  createToolServer, updateToolServer, deleteToolServer, replaceToolServerSecret,
  clearToolServerSecret, refreshToolServer, setToolServerTool, type ToolServerAdmin,
} from '../../lib/api'
import { PageHeader } from '../layout/PageHeader'
import { ToolServerForm, button, field, primary } from './ToolServerForm'
import { ToolList } from './ToolList'
import { useToolServers } from './useToolServers'

type Run = ReturnType<typeof useToolServers>['run']

function ServerCard({ orgId, server, busy, available, run }: {
  orgId: string; server: ToolServerAdmin; busy: boolean; available: boolean; run: Run
}) {
  const [edit, setEdit] = useState(false)
  const [secret, setSecret] = useState('')
  const [deleting, setDeleting] = useState(false)
  const id = server.id
  return <section className="space-y-4 rounded-xl border border-line p-4">
    <div><h2 className="text-xl font-semibold break-words">{server.name}</h2>
      <p className="break-all text-muted">{server.url}</p>
      <p>{server.level === 'confidential' ? 'Confidentiel' : 'Standard'}</p>
      <p>{server.secret_set ? 'Secret enregistré' : 'Aucun secret enregistré'}</p>
      {!server.host_allowed && <p role="status" className="text-warn">Hôte non autorisé.</p>}
    </div>
    <div className="flex flex-wrap gap-2">
      <button className={button} disabled={busy} onClick={() => setEdit(!edit)}>Modifier {server.name}</button>
      <button className={button} disabled={busy || !available || !server.host_allowed}
        onClick={() => void run(() => refreshToolServer(orgId, id))}>Relire les outils</button>
      <button className={button} disabled={busy} onClick={() => setDeleting(true)}>Supprimer {server.name}</button>
    </div>
    {edit && <ToolServerForm server={server} busy={busy} onCancel={() => setEdit(false)}
      onSave={async ({ name, url, level }) => {
        const ok = await run(() => updateToolServer(orgId, id, { name, url, level }))
        if (ok) setEdit(false)
        return ok
      }} />}
    {deleting && <div role="group" aria-label="Confirmer la suppression" className="space-y-2">
      <p>Supprimer ce serveur et son secret ?</p>
      <button className={button} disabled={busy} onClick={() => void run(() => deleteToolServer(orgId, id))}>Confirmer la suppression</button>
      <button className={button} onClick={() => setDeleting(false)}>Annuler</button>
    </div>}
    <form className="space-y-2" onSubmit={(e) => {
      e.preventDefault()
      if (secret) void run(() => replaceToolServerSecret(orgId, id, secret)).then((ok) => { if (ok) setSecret('') })
    }}>
      <label className="block">Nouveau secret de {server.name}<input className={field} type="password"
        autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} /></label>
      <div className="flex flex-wrap gap-2">
        <button className={button} disabled={busy || !available || !secret}>Remplacer le secret</button>
        {server.secret_set && <button type="button" className={button} disabled={busy}
          onClick={() => void run(() => clearToolServerSecret(orgId, id))}>Effacer le secret</button>}
      </div>
    </form>
    <ToolList server={server} busy={busy} available={available}
      onSave={(name, setting) => run(() => setToolServerTool(orgId, id, name, setting))} />
  </section>
}

export function ToolServersPanel({ orgId }: { orgId: string }) {
  const { data, error, busy, run } = useToolServers(orgId)
  const [adding, setAdding] = useState(false)
  return <div className="flex h-full flex-col">
    <PageHeader><h1 className="text-xl font-semibold">Serveurs MCP</h1></PageHeader>
    <div className="mx-auto w-full max-w-4xl space-y-4 overflow-y-auto p-4">
      {error && <p role="alert" className="text-danger">{error}</p>}
      {busy && <p role="status">Chargement…</p>}
      {data && !data.available && <p role="status">Les outils externes ne sont pas disponibles.</p>}
      {data && <>
        <p className="text-muted break-words">Hôtes autorisés : {data.allowed_hosts.join(', ') || 'Aucun'}</p>
        {data.available && !adding && <button className={primary} disabled={busy || data.servers.length >= data.max_servers}
          onClick={() => setAdding(true)}>Ajouter</button>}
        {adding && data.available && <ToolServerForm busy={busy} onCancel={() => setAdding(false)}
          onSave={async (value) => {
            const ok = await run(() => createToolServer(orgId, value))
            if (ok) setAdding(false)
            return ok
          }} />}
        {data.servers.map((server) => <ServerCard key={server.id} orgId={orgId} server={server}
          busy={busy} available={data.available} run={run} />)}
      </>}
      {!data && !busy && <button className={button} onClick={() => void run()}>Réessayer</button>}
    </div>
  </div>
}
