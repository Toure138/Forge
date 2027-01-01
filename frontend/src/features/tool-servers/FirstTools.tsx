import type { ToolView } from '../../lib/api'
import { MAIN_BUTTON } from '../agents/styles'

/**
 * Connected, and still of no use to anyone: the tools to begin with, named, opened by one click of
 * the administrator. They open as actions: Forge asks the person before each call.
 */
export function FirstTools({ tools, serverName, disabled, onOpen }: {
  tools: ToolView[]; serverName: string; disabled: boolean; onOpen: () => void
}) {
  return <div role="group" aria-label={`Premiers outils de ${serverName}`} className="space-y-2 rounded-lg border border-warn p-3">
    <p className="font-semibold">Aucun outil ouvert : personne ne peut s'en servir.</p>
    <ul className="text-sm wrap-anywhere">{tools.map((tool) => <li key={tool.name}>{tool.name}</li>)}</ul>
    <button type="button" className={MAIN_BUTTON} disabled={disabled} onClick={onOpen}>
      {tools.length === 1 ? 'Ouvrir cet outil' : `Ouvrir ces ${tools.length} outils`}</button>
    <p className="text-sm text-muted">Un accord sera demandé avant chaque appel.</p>
  </div>
}
