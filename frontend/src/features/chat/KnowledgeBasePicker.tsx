import { useId } from 'react'
import { messageFor } from '../../lib/errors'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'
import type { KnowledgeBasesState } from '../knowledge-bases/useKnowledgeBases'

/** FR-46, R9: the most bases of one conversation (the platform's bound; the server checks it). */
export const MAX_CONVERSATION_KNOWLEDGE_BASES = 10

interface Props {
  /** My bases (`useKnowledgeBases`): a member of a base can read it (FR-4). */
  state: KnowledgeBasesState
  /** The bases chosen for the next conversation, in the order they were chosen. */
  selected: readonly string[]
  onChange: (ids: string[]) => void
  disabled?: boolean
}

const NO_BASE =
  "Vous n'êtes membre d'aucune base de connaissances. Créez-en une ou demandez à y être ajouté."

/**
 * Choice of the bases of a new conversation with the RAG agent (FR-46, FR-70, AC-84), before its
 * first message: one native check box per base I can read, from 1 to 10. Only my bases are
 * offered, never the administration list of every base. The names are plain text.
 */
export function KnowledgeBasePicker({ state, selected, onChange, disabled = false }: Props) {
  const hintId = useId()

  if (state.status === 'loading') {
    return <p className="text-muted">Chargement des bases…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code)}
      </p>
    )
  }
  if (state.bases.length === 0) {
    return <p className="text-warn">{NO_BASE}</p>
  }
  const full = selected.length >= MAX_CONVERSATION_KNOWLEDGE_BASES

  const toggle = (id: string, checked: boolean) => {
    if (checked) {
      if (!selected.includes(id) && !full) onChange([...selected, id])
    } else {
      onChange(selected.filter((s) => s !== id))
    }
  }

  return (
    <fieldset aria-describedby={hintId}>
      <legend className="mb-2 font-semibold">Bases de la conversation</legend>
      <ul className="flex flex-wrap gap-2">
        {state.bases.map((base) => {
          const checked = selected.includes(base.id)
          return (
            <li key={base.id} className="max-w-full">
              <label className="flex min-h-11 cursor-pointer items-center gap-2.5 rounded-lg border border-line px-3 py-2 text-[0.9375rem] leading-snug has-checked:border-edge has-checked:bg-control has-disabled:cursor-default has-disabled:opacity-60">
                <input
                  type="checkbox"
                  className="size-4 shrink-0 accent-brand"
                  checked={checked}
                  disabled={disabled || (full && !checked)}
                  onChange={(e) => toggle(base.id, e.target.checked)}
                />
                <span className="break-all">{base.name}</span>{' '}
                <span className="text-muted">{`(${LEVEL_LABELS[base.level]})`}</span>
              </label>
            </li>
          )
        })}
      </ul>
      <p id={hintId} className={`mt-2 text-sm ${full ? 'text-warn' : 'text-muted'}`}>
        {selected.length === 0
          ? 'Choisissez au moins une base.'
          : full
            ? `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par conversation.`
            : 'Les bases restent fixées pour toute la conversation.'}
      </p>
    </fieldset>
  )
}
