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
  /** An attached file is enough to start the conversation (spec 017, FR-3). */
  optional?: boolean
  /** False: nothing else than bases can be read (« Automatique », spec 038). */
  takesFiles?: boolean
  /**
   * The bases of a conversation (default), or those plugged into an agent (spec 009) or a workflow
   * (spec 018), or a task of a method (spec 039).
   */
  purpose?: Purpose
  /**
   * Bases already plugged into it that I can no longer read (spec 009, FR-19): never named,
   * they can only be unplugged.
   */
  unreadable?: readonly string[]
}

type Purpose = 'conversation' | 'agent' | 'workflow' | 'method'

interface Wording {
  legend: string
  full: string
  /** Under the list, once a base is chosen. */
  chosen: string | null
  list: string
  item: string
  /** The level of a base, beside its name or under it. */
  level: (label: string) => string
  levelClass: string
  /** Under a base that I can no longer read. */
  unreadable: string
}

const ROWS = {
  list: '',
  item: 'grid min-h-15 cursor-pointer grid-cols-[auto_1fr] items-center gap-x-3 border-b border-line py-2 has-disabled:cursor-default has-disabled:opacity-60 [&>input]:row-span-2 [&>input]:size-5',
  level: (label: string) => `Niveau ${label.toLowerCase()}`,
  levelClass: 'text-sm text-muted',
}

const WORDING: Readonly<Record<Purpose, Wording>> = {
  conversation: {
    legend: 'Bases de la conversation',
    full: `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par conversation.`,
    chosen: null,
    list: 'flex flex-wrap gap-2',
    item: 'flex min-h-11 cursor-pointer items-center gap-2.5 rounded-lg border border-line px-3 py-2 text-[0.9375rem] leading-snug has-checked:border-edge has-checked:bg-control has-disabled:cursor-default has-disabled:opacity-60',
    level: (label) => `(${label})`,
    levelClass: 'text-muted',
    unreadable: '',
  },
  agent: {
    legend: 'Bases interrogées',
    full: `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par assistant.`,
    chosen: null,
    ...ROWS,
    unreadable: "Vous n'y avez plus accès. Elle sert encore aux personnes qui peuvent la lire.",
  },
  workflow: {
    legend: 'Bases où chercher',
    full: `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par workflow.`,
    chosen: null,
    ...ROWS,
    unreadable: "Vous n'y avez plus accès : rien n'y sera cherché. Décochez-la pour la débrancher.",
  },
  method: {
    legend: 'Bases où chercher',
    full: `${MAX_CONVERSATION_KNOWLEDGE_BASES} bases au plus par méthode.`,
    chosen: null,
    ...ROWS,
    unreadable: "Vous n'y avez plus accès : la méthode ne peut pas être lancée avec elle.",
  },
}

const NO_BASE =
  "Vous n'êtes membre d'aucune base de connaissances. Créez-en une ou demandez à y être ajouté."

/**
 * Choice of the bases of a new conversation with the RAG agent (FR-46, FR-70, AC-84), before its
 * first message: one native check box per base I can read, from 1 to 10. Only my bases are
 * offered, never the administration list of every base. The names are plain text.
 * Another `purpose`: the bases of a configured agent (spec 009) or of a workflow, in its form.
 */
export function KnowledgeBasePicker({
  state,
  selected,
  onChange,
  disabled = false,
  optional = false,
  takesFiles = true,
  purpose = 'conversation',
  unreadable = [],
}: Props) {
  const hintId = useId()
  const wording = WORDING[purpose]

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
  if (state.bases.length === 0 && unreadable.length === 0) {
    return <p className="text-warn">{NO_BASE}</p>
  }
  const full = selected.length >= MAX_CONVERSATION_KNOWLEDGE_BASES
  // The line of the model says it already, just under.
  const isSaid = purpose === 'conversation' && selected.length === 0 && !optional

  const toggle = (id: string, checked: boolean) => {
    if (checked) {
      if (!selected.includes(id) && !full) onChange([...selected, id])
    } else {
      onChange(selected.filter((s) => s !== id))
    }
  }

  return (
    <fieldset aria-describedby={hintId}>
      <legend className="mb-2 font-semibold">{wording.legend}</legend>
      <ul className={wording.list}>
        {state.bases.map((base) => {
          const checked = selected.includes(base.id)
          return (
            <li key={base.id} className="max-w-full">
              <label className={wording.item}>
                <input
                  type="checkbox"
                  className="size-4 shrink-0 accent-brand"
                  checked={checked}
                  disabled={disabled || (full && !checked)}
                  onChange={(e) => toggle(base.id, e.target.checked)}
                />
                <span className="break-all">{base.name}</span>{' '}
                <span className={wording.levelClass}>
                  {wording.level(LEVEL_LABELS[base.level])}
                </span>
              </label>
            </li>
          )
        })}
        {unreadable.map((id, i) => (
          <li key={id} className="max-w-full">
            <label className={wording.item}>
              <input
                type="checkbox"
                className="shrink-0 accent-brand"
                checked={selected.includes(id)}
                disabled={disabled || (full && !selected.includes(id))}
                onChange={(e) => toggle(id, e.target.checked)}
              />
              <span>Base non accessible{unreadable.length > 1 && ` (${i + 1})`}</span>{' '}
              <span className={wording.levelClass}>{wording.unreadable}</span>
            </label>
          </li>
        ))}
      </ul>
      <p id={hintId} className={isSaid ? 'sr-only' : `mt-2 text-sm ${full ? 'text-warn' : 'text-muted'}`}>
        {selected.length === 0
          ? optional
            ? takesFiles && 'Sans base, seuls vos fichiers joints seront lus.'
            : 'Choisissez au moins une base.'
          : full
            ? wording.full
            : wording.chosen}
      </p>
    </fieldset>
  )
}
