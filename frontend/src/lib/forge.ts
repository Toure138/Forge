/** Display labels of a discussion with « Forge » (spec 040); exhaustive over the closed words. */
import type { ActionKind, ForgeAction, ForgeScreen, FoundKind, MessageMode } from './api'
import { MODE_LABELS } from './choice'

export const ACTION_LABELS: Readonly<Record<ActionKind, string>> = {
  launch: 'Lancer un workflow',
  ask_agent: 'Demander à un agent',
  make_workflow: 'Préparer un workflow',
  make_agent: 'Préparer un agent',
  find: 'Retrouver',
  open_screen: 'Ouvrir un écran',
}

export const FOUND_LABELS: Readonly<Record<FoundKind, string>> = {
  workflow: 'Workflow',
  method: 'Méthode',
  agent: 'Agent',
  document: 'Document',
  conversation: 'Conversation',
}

/** As the menu names them. */
export const SCREEN_LABELS: Readonly<Record<ForgeScreen, string>> = {
  history: 'Historique',
  agents: 'Agents',
  knowledge_bases: 'Bases de connaissances',
  drive: 'Mon Drive',
  browsers: 'Mes navigateurs',
  spending: 'Dépenses',
  members: 'Membres',
  tool_servers: 'Serveurs MCP',
  audit: 'Journal',
  models: 'Modèles',
  organization: 'Organisation',
}

export const MESSAGE_MODE_LABELS: Readonly<Record<MessageMode, string>> = {
  ...MODE_LABELS,
  agent: 'Agent partagé',
  action: 'Action ouverte',
}

/** FR-15: nothing says that something exists that the person may not see. */
export const NOT_FOUND: Readonly<Partial<Record<ActionKind, string>>> = {
  launch: 'Aucun de vos workflows ne correspond.',
  ask_agent: 'Aucun de vos agents ne correspond.',
  find: "Rien de tel parmi ce que vous pouvez ouvrir.",
}

export const NOT_ALLOWED = "Vous n'avez pas accès à cet écran."

/** What the card asks, or says. */
export function actionTitle({ kind, screen, allowed, candidates }: ForgeAction): string {
  if (!allowed) return NOT_ALLOWED
  if (candidates.length === 0 && NOT_FOUND[kind] !== undefined) return NOT_FOUND[kind]
  switch (kind) {
    case 'launch':
      return candidates.length > 1 ? 'Quel workflow lancer ?' : 'Lancer ce workflow ?'
    case 'ask_agent':
      return candidates.length > 1 ? 'À quel agent demander ?' : 'Demander à cet agent ?'
    case 'make_workflow':
      return 'Préparer un workflow à partir de votre demande ?'
    case 'make_agent':
      return 'Préparer un agent à partir de votre demande ?'
    case 'find':
      return 'Trouvé :'
    case 'open_screen':
      return screen === null ? NOT_ALLOWED : `Cela se fait dans « ${SCREEN_LABELS[screen]} ».`
  }
}
