/** Display labels of the workflows (spec 018). The rules of FR-5 have theirs in `errors.ts`. */
import type { WorkflowBlock } from './api'

export const BLOCK_LABELS: Readonly<Record<WorkflowBlock, string>> = {
  ask: 'Demander',
  search: 'Chercher',
  read: 'Lire',
  write: 'Rédiger',
  approve: 'Faire valider',
}
