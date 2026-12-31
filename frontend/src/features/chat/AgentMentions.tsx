import type { AgentChoice } from './chatDraft'
import { mentionId } from './mention'

interface Props {
  id: string
  agents: readonly AgentChoice[]
  active: number
  onChoose: (agent: AgentChoice) => void
}

/** The agents that « @ » offers, over the field, which keeps the focus (WAI-ARIA combobox). */
export function AgentMentions({ id, agents, active, onChoose }: Props) {
  return (
    <ul
      id={id}
      role="listbox"
      aria-label="Assistants"
      className="absolute inset-x-0 bottom-full z-10 mb-1 max-h-[40dvh] overflow-y-auto rounded-lg border border-edge bg-page p-1 shadow-md"
    >
      {agents.map((agent, i) => (
        <li
          key={agent.key}
          id={mentionId(id, i)}
          role="option"
          aria-selected={i === active}
          // The field keeps the focus.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onChoose(agent)}
          className="flex min-h-11 cursor-pointer items-baseline gap-2 rounded-md px-3 py-2 hover:bg-control aria-selected:bg-control"
        >
          <span className="min-w-0 truncate font-medium">{agent.name}</span>
          {agent.note !== null && (
            <span className="min-w-0 truncate text-sm text-muted">{agent.note}</span>
          )}
        </li>
      ))}
    </ul>
  )
}
