import type { ToolServerChoice } from '../../lib/api'
import { AuthorizeAt } from '../applications/Authorize'
import { MoreAbout } from '../layout/MoreAbout'
import { serverAuthorization } from '../tool-servers/serverAuthorization'

export function ToolServerPicker({ orgId, servers, selected, onSelect, onConnected, disabled }: {
  orgId: string
  servers: ToolServerChoice[]
  selected: ToolServerChoice | null
  onSelect: (id: string | null) => void
  /** My account has just been connected: the choices are read again. */
  onConnected: () => void
  disabled: boolean
}) {
  if (!servers.length) return null
  return <section className="space-y-2">
    <label className="block font-semibold">Application
      <select className="mt-1 block w-full rounded-lg border border-edge bg-page p-2 text-ink"
        value={selected?.id ?? ''} disabled={disabled}
        onChange={(e) => onSelect(e.target.value || null)}>
        <option value="">Aucun</option>
        {servers.map((server) => <option key={server.id} value={server.id}>{server.name}</option>)}
      </select>
    </label>
    {selected && <div className="space-y-2 rounded-lg border border-line p-3 text-sm break-words">
      <p className="font-semibold">{selected.name}</p>
      {(selected.connection === 'none' || selected.connection === 'reconnect') &&
        <div className="flex flex-wrap items-center gap-2">
          <AuthorizeAt key={selected.id} name={selected.name} state={selected.connection === 'none' ? 'to_connect' : 'reconnect'}
            authorization={serverAuthorization(orgId, selected.id)} onReload={onConnected} />
        </div>}
      <p>Ce que vous écrivez et ce que l'application répond peuvent être envoyés à cette application et au modèle affiché.</p>
      <p>Les actions ne partent jamais sans votre clic.</p>
      <MoreAbout about={selected.name} label="Détails">
        <p>{selected.host}</p>
        <ul className="list-disc pl-5">{selected.tools.map((tool) =>
        <li key={tool.name}>{tool.name} — {tool.kind === 'action' ? 'demande votre accord' : 'lecture sans accord'}</li>)}</ul>
      </MoreAbout>
    </div>}
  </section>
}
