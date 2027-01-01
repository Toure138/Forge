import { useState } from 'react'
import type { ToolKind, ToolServerAdmin, ToolSetting, ToolUnusableReason, ToolView } from '../../lib/api'
import { FIELD, SMALL_BUTTON } from '../agents/styles'

const reasons: Record<ToolUnusableReason, string> = {
  name_invalid: 'Nom invalide', name_reserved: 'Nom réservé',
  description_too_long: 'Description trop longue', schema_too_long: 'Paramètres trop longs',
  schema_unsupported: 'Description des paramètres incompatible',
}

const LONG = 200
/** Beyond, a field to find a tool. */
const MANY = 10

function ToolRow({ tool, limit, busy, available, onSave }: {
  tool: ToolView; limit: boolean; busy: boolean; available: boolean; onSave: (setting: ToolSetting) => Promise<boolean>
}) {
  const [kind, setKind] = useState<ToolKind>(tool.kind)
  const isLong = tool.description.length > LONG
  // What changed is read whole before it is approved again.
  const [isWhole, setIsWhole] = useState(tool.changed)
  const usable = tool.present && tool.unusable_reason === null
  return <article className="space-y-2 rounded-lg border border-line p-3 break-words">
    <h3 className="font-semibold">{tool.name}</h3>
    <p className={`whitespace-pre-wrap ${isLong && !isWhole ? 'line-clamp-2' : ''}`}>{tool.description}</p>
    {isLong && <button type="button" aria-expanded={isWhole} onClick={() => setIsWhole(!isWhole)}
      className="w-fit cursor-pointer text-sm underline pointer-coarse:py-3">{isWhole ? 'Réduire' : 'Tout lire'}<span className="sr-only"> : {tool.name}</span></button>}
    <details><summary className="w-fit cursor-pointer text-sm underline pointer-coarse:py-3">Paramètres</summary>
      <pre className="whitespace-pre-wrap break-all text-sm">{tool.input_schema_text}</pre></details>
    {tool.declares_read_only && <p className="text-sm text-muted">Le serveur déclare lecture seule.</p>}
    {!usable && <p className="text-warn">Non utilisable — {tool.unusable_reason ? reasons[tool.unusable_reason] : 'Outil absent'}</p>}
    {tool.changed && <div className="text-warn">
      <p className="font-semibold">Modifié, à revoir</p>
      {tool.approved && <div className="text-ink">
        <p>Version approuvée</p><p className="whitespace-pre-wrap">{tool.approved.description}</p>
        <pre className="whitespace-pre-wrap break-all">{tool.approved.input_schema_text}</pre>
        <p>Nouvelle version affichée ci-dessus.</p>
      </div>}
    </div>}
    {usable && <>
      <label className="block">Classement de {tool.name}
        <select className={`${FIELD} mt-1`} value={kind} disabled={busy} onChange={(e) => setKind(e.target.value as ToolKind)}>
          <option value="action">Action</option><option value="read">Lecture</option>
        </select>
      </label>
      {kind === 'read' && <p className="text-sm text-warn">L'assistant l'appellera sans vous demander ; ce qu'il envoie part quand même au serveur.</p>}
      <div className="flex flex-wrap gap-2">
        <button type="button" className={SMALL_BUTTON} disabled={busy || !available || (!tool.open && limit)}
          onClick={() => void onSave({open: true, kind, fingerprint: tool.fingerprint})}>
          {tool.open ? 'Enregistrer le classement' : 'Ouvrir'} {tool.name}
        </button>
        {tool.open && <button type="button" className={SMALL_BUTTON} disabled={busy}
          onClick={() => void onSave({open: false, kind: tool.kind, fingerprint: tool.fingerprint})}>Fermer {tool.name}</button>}
      </div>
      {!tool.open && limit && <p className="text-warn">20 outils ouverts au maximum.</p>}
    </>}
  </article>
}

export function ToolList({ server, busy, available, onSave }: {
  server: ToolServerAdmin; busy: boolean; available: boolean
  onSave: (name: string, setting: ToolSetting) => Promise<boolean>
}) {
  const limit = server.tools.filter((tool) => tool.open).length >= 20
  const [words, setWords] = useState('')
  const sought = words.trim().toLowerCase()
  const found = server.tools.filter((tool) => `${tool.name} ${tool.description}`.toLowerCase().includes(sought))
  return <div className="space-y-3 pt-2">
    {server.tools.length > MANY && <input type="search" className={FIELD} value={words} aria-label={`Chercher un outil de ${server.name}`}
      placeholder="Chercher un outil" onChange={(e) => setWords(e.target.value)} />}
    {found.length === 0 && sought !== '' && <p className="text-muted">Aucun outil trouvé.</p>}
    {found.map((tool) => <ToolRow key={tool.name + tool.fingerprint + tool.kind}
      tool={tool} limit={limit} busy={busy} available={available && server.host_allowed}
      onSave={(setting) => onSave(tool.name, setting)} />)}
  </div>
}
