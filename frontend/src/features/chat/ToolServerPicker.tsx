import type { ToolServerChoice } from '../../lib/api'

export function ToolServerPicker({ servers, selected, onSelect, disabled }: {
  servers: ToolServerChoice[]
  selected: ToolServerChoice | null
  onSelect: (id: string | null) => void
  disabled: boolean
}) {
  if (!servers.length) return null
  return <section className="space-y-2">
    <label className="block font-semibold">Serveur externe
      <select className="mt-1 block w-full rounded-lg border border-edge bg-page p-2 text-ink"
        value={selected?.id ?? ''} disabled={disabled}
        onChange={(e) => onSelect(e.target.value || null)}>
        <option value="">Aucun</option>
        {servers.map((server) => <option key={server.id} value={server.id}>{server.name}</option>)}
      </select>
    </label>
    {selected && <div className="space-y-2 rounded-lg border border-line p-3 text-sm break-words">
      <p className="font-semibold">{selected.name}</p>
      <p>{selected.host}</p>
      <ul className="list-disc pl-5">{selected.tools.map((tool) =>
        <li key={tool.name}>{tool.name} — {tool.kind === 'action' ? 'demande votre accord' : 'lecture sans accord'}</li>)}</ul>
      <p>Ce que vous écrivez et ce que le serveur répond peuvent être envoyés à ce serveur et au modèle affiché.</p>
      <p>Les actions ne partent jamais sans votre clic.</p>
    </div>}
  </section>
}
