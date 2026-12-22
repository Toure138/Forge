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
    return <p className="text-sm text-slate-500">Chargement des bases…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-sm text-red-600">
        {messageFor(state.code)}
      </p>
    )
  }
  if (state.bases.length === 0) {
    return <p className="text-sm text-amber-700">{NO_BASE}</p>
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
    <fieldset
      aria-describedby={hintId}
      className="space-y-1 rounded-lg border border-slate-200 p-3 text-sm"
    >
      <legend className="px-1 font-medium">Bases de la conversation</legend>
      <ul className="flex flex-wrap gap-x-4 gap-y-1">
        {state.bases.map((base) => {
          const checked = selected.includes(base.id)
          return (
            <li key={base.id}>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled || (full && !checked)}
                  onChange={(e) => toggle(base.id, e.target.checked)}
                />
                <span className="break-all">{base.name}</span>{' '}
                <span className="text-slate-500">{`(${LEVEL_LABELS[base.level]})`}</span>
              </label>
            </li>
          )
        })}
      </ul>
      <p id={hintId} className={full ? 'text-amber-700' : 'text-slate-500'}>
        {selected.length === 0
          ? 'Choisissez au moins une base.'
          : full
            ? `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par conversation.`
            : 'Les bases restent fixées pour toute la conversation.'}
      </p>
    </fieldset>
  )
}
