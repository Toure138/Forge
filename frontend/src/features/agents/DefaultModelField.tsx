import { useId } from 'react'
import type { CatalogModel } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { DESTINATION_SENTENCES, DOCUMENTS_SENTENCES } from '../../lib/models'
import type { UsableModelsState } from '../chat/useUsableModels'

interface Props {
  /** The models usable with the bases chosen that I can read (`useUsableModels`). */
  state: UsableModelsState
  /** Null: the organization's default. */
  value: string | null
  onChange: (modelId: string | null) => void
  purpose?: Purpose
}

/** An agent is used by several people; a workflow (spec 018), by the one who writes it. */
type Purpose = 'agent' | 'workflow'

const WORDING: Readonly<Record<Purpose, { notPermitted: string; otherwise: string }>> = {
  agent: {
    notPermitted: 'Non permis : une base de cet assistant est confidentielle.',
    otherwise: 'chaque personne devra choisir son modèle.',
  },
  workflow: {
    notPermitted: 'Non permis : une base de ce workflow est confidentielle.',
    otherwise: 'vous devrez en choisir un à chaque lancement.',
  },
}

/**
 * The default model of an agent, or of a workflow (optional, FR-13). It only prepares the choice of
 * each conversation or launch, checked again by the server. The one already chosen always stays in
 * the list, even if it can no longer be used: it changes only when its owner picks another one.
 */
export function DefaultModelField(props: Props) {
  return (
    <fieldset>
      <legend className="font-semibold">Modèle par défaut</legend>
      <Choices {...props} />
    </fieldset>
  )
}

function Choices({ state, value, onChange, purpose = 'agent' }: Props) {
  const name = useId()
  const { notPermitted, otherwise } = WORDING[purpose]
  if (state.status === 'needs_bases') {
    return (
      <p className="mt-2 text-sm text-muted">Choisissez d'abord une base que vous pouvez lire.</p>
    )
  }
  if (state.status === 'loading') {
    return <p className="mt-2 text-sm text-muted">Chargement des modèles…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="mt-2 text-danger">
        {messageFor(state.code)}
      </p>
    )
  }
  const { models, notPermittedForConfidential: refused, defaultModelId } = state
  const organizationDefault = models.find((m) => m.id === defaultModelId)
  const listed = [...models, ...refused].some((m) => m.id === value)

  const choice = (id: string | null, label: string, note: string, disabled = false) => (
    <label
      key={id ?? ''}
      className="flex min-h-15 cursor-pointer items-center gap-3 border-b border-line py-2 has-disabled:cursor-default has-disabled:text-muted"
    >
      <input
        type="radio"
        name={name}
        checked={value === id}
        disabled={disabled}
        onChange={() => onChange(id)}
        className="size-5 shrink-0 accent-brand"
      />
      <span className="min-w-0">
        <span className="block font-medium wrap-anywhere">{label}</span>{' '}
        <span className="block text-sm text-pretty text-muted">{note}</span>
      </span>
    </label>
  )
  const known = (model: CatalogModel) =>
    choice(
      model.id,
      model.display_name,
      purpose === 'workflow'
        ? DOCUMENTS_SENTENCES[model.provider]
        : DESTINATION_SENTENCES[model.data_destination],
    )

  return (
    <>
      {choice(
        null,
        "Celui de l'organisation",
        organizationDefault === undefined
          ? `Il ne peut pas être utilisé avec ces bases : ${otherwise}`
          : `${organizationDefault.display_name} aujourd'hui.`,
      )}
      {models.map(known)}
      {refused.map((model) => choice(model.id, model.display_name, notPermitted, true))}
      {value !== null && !listed &&
        choice(
          value,
          value,
          `Il n'est plus utilisable. Choisissez-en un autre, sinon ${otherwise}`,
        )}
    </>
  )
}
