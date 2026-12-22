import type { CatalogModel } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import {
  DESTINATION_SENTENCES,
  PROVIDER_LABELS,
  formatCost,
  modelRefLabel,
} from '../../lib/models'
import type { UsableModelsState } from './useUsableModels'

interface Props {
  state: UsableModelsState
  /** The model of the next conversation (`useUsableModels().selected`). */
  selected: string | null
  onSelect: (modelId: string) => void
  disabled?: boolean
}

const NO_DEFAULT =
  "Le modèle par défaut de votre organisation n'est pas utilisable pour cet agent. Choisissez un modèle pour commencer."

const NEEDS_BASES = "Choisissez d'abord les bases de la conversation."

/** FR-70: why a model is not offered for a confidential base (its name comes from the catalog). */
function notPermittedSentence(model: CatalogModel): string {
  return `${model.display_name} n'est pas permis pour les bases confidentielles dans votre organisation.`
}

/**
 * Choice of the model of a new conversation (FR-32), before its first message: the usable models,
 * the default preselected, and the provider, data destination and cost of the selected one. One
 * model: shown without a choice. None: an explanation (the chat disables sending).
 *
 * Spec 004 (FR-54, FR-70, AC-68, AC-84): for the RAG agent, the list depends on the chosen bases;
 * in a confidential scope, each model left out by confidentiality alone is named with the reason,
 * and when no model is left for that reason alone, the user is asked to contact an administrator.
 */
export function ModelPicker({ state, selected, onSelect, disabled = false }: Props) {
  if (state.status === 'needs_bases') {
    return <p className="text-sm text-slate-500">{NEEDS_BASES}</p>
  }
  if (state.status === 'loading') {
    return <p className="text-sm text-slate-500">Chargement des modèles…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-sm text-red-600">
        {messageFor(state.code)}
      </p>
    )
  }
  if (state.models.length === 0) {
    // Mirror of `decide()`: « no confidential model » only when confidentiality alone is the reason.
    const onlyConfidentiality =
      state.confidentialScope && state.notPermittedForConfidential.length > 0
    return (
      <p className="text-sm text-amber-700">
        {messageFor(onlyConfidentiality ? 'no_confidential_model' : 'no_usable_model')}
      </p>
    )
  }
  const model = state.models.find((m) => m.id === selected)

  return (
    <div className="space-y-2 rounded-lg border border-slate-200 p-3 text-sm">
      {state.models.length === 1 ? (
        <p>
          <span className="text-slate-500">Modèle : </span>
          <span className="font-medium">{state.models[0].display_name}</span>
        </p>
      ) : (
        <select
          aria-label="Modèle"
          className="rounded border border-slate-300 bg-white px-2 py-1"
          value={selected ?? ''}
          disabled={disabled}
          onChange={(e) => e.target.value !== '' && onSelect(e.target.value)}
        >
          {selected === null && (
            <option value="" disabled>
              Choisissez un modèle
            </option>
          )}
          {state.models.map((m) => (
            <option key={m.id} value={m.id} title={m.description}>
              {modelRefLabel(m)}
            </option>
          ))}
        </select>
      )}
      {model === undefined ? (
        <p className="text-amber-700">{NO_DEFAULT}</p>
      ) : (
        <ModelDetails model={model} />
      )}
      {state.notPermittedForConfidential.length > 0 && (
        <ul aria-label="Modèles non permis pour ces bases" className="text-slate-600">
          {state.notPermittedForConfidential.map((m) => (
            <li key={m.id}>{notPermittedSentence(m)}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ModelDetails({ model }: { model: CatalogModel }) {
  return (
    <div role="group" aria-label="Détails du modèle" className="space-y-0.5 text-slate-600">
      <p>{model.description}</p>
      <p>Fournisseur : {PROVIDER_LABELS[model.provider]}</p>
      <p>{DESTINATION_SENTENCES[model.data_destination]}</p>
      <p>Coût indicatif : {formatCost(model)}</p>
    </div>
  )
}
