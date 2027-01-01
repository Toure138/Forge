import type { ToolServerAdmin, ToolView } from '../../lib/api'

/** To begin with: a few, since each tool open weighs on every message. */
const FEW = 5
/** What a question needs first. */
const ORDER = [['search', 'find'], ['fetch', 'read'], ['get', 'list', 'query']]

function rank({ name }: ToolView): number {
  const words = name.toLowerCase().split(/[^a-z]+/)
  const at = ORDER.findIndex((some) => some.some((word) => words.includes(word)))
  return at === -1 ? ORDER.length : at
}

/** That the server says only read. A hint to sort them, never a right (ADR-0020). */
export function firstTools({ tools }: ToolServerAdmin): ToolView[] {
  if (tools.some((tool) => tool.open)) return []
  return tools
    .filter((tool) => tool.declares_read_only === true && tool.present && tool.unusable_reason === null && !tool.changed)
    .sort((a, b) => rank(a) - rank(b) || a.name.length - b.name.length || a.name.localeCompare(b.name))
    .slice(0, FEW)
}
