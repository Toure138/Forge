import type { CatalogModel } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import {
  DESTINATION_SENTENCES,
  PROVIDER_LABELS,
  formatCost,
  modelRefLabel,
} from '../../lib/models'
import { Icon } from '../layout/Icon'
import type { UsableModelsState } from './useUsableModels'

interface Props {
  state: UsableModelsState
  /** The model of the next conversation (`useUsableModels().selected`). */
  selected: string | null
  onSelect: (modelId: string) => void
  /** Configured agent without a usable default (spec 009): even a single model is to be chosen. */
  mustChoose?: boolean
  disabled?: boolean
}

const NO_DEFAULT =
  "Le modèle par défaut de votre organisation n'est pas utilisable pour cet agent. Choisissez un modèle pour commencer."

const NO_AGENT_DEFAULT =
  "Le modèle prévu pour cet agent n'est pas utilisable. Choisissez un modèle pour commencer."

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
export function ModelPicker({
  state,
  selected,
  onSelect,
  mustChoose = false,
  disabled = false,
}: Props) {
  if (state.status === 'needs_bases') {
    return <p className="text-muted">{NEEDS_BASES}</p>
  }
  if (state.status === 'loading') {
    return <p className="text-muted">Chargement des modèles…</p>
  }
  if (state.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code)}
      </p>
    )
  }
  if (state.models.length === 0) {
    // Mirror of `decide()`: « no confidential model » only when confidentiality alone is the reason.
    const onlyConfidentiality =
      state.confidentialScope && state.notPermittedForConfidential.length > 0
    return (
      <p role="alert" className="text-warn">
        {messageFor(onlyConfidentiality ? 'no_confidential_model' : 'no_usable_model')}
      </p>
    )
  }
  const model = state.models.find((m) => m.id === selected)

  return (
    <div className="space-y-3">
      {state.models.length === 1 && !mustChoose ? (
        <p>
          <span className="text-muted">Modèle : </span>
          <span className="font-semibold">{state.models[0].display_name}</span>
        </p>
      ) : (
        <div className="relative w-fit max-w-full">
          <select
            aria-label="Modèle"
            className="min-h-11 w-full cursor-pointer appearance-none truncate rounded-lg border border-edge bg-field pr-10 pl-3 font-medium disabled:cursor-default disabled:opacity-60"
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
          <Icon
            name="down"
            className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2"
          />
        </div>
      )}
      {model === undefined ? (
        <p className="text-warn">{mustChoose ? NO_AGENT_DEFAULT : NO_DEFAULT}</p>
      ) : (
        <ModelDetails model={model} />
      )}
      {state.notPermittedForConfidential.length > 0 && (
        <ul aria-label="Modèles non permis pour ces bases" className="text-sm text-muted">
          {state.notPermittedForConfidential.map((m) => (
            <li key={m.id}>{notPermittedSentence(m)}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Closed at first: the chat shows the name of the model alone, and the rest to who asks. */
function ModelDetails({ model }: { model: CatalogModel }) {
  return (
    <details aria-label="Détails du modèle" className="w-fit max-w-full text-sm text-muted">
      <summary className="cursor-pointer py-1 underline">Détails</summary>
      <div className="space-y-0.5 pt-1">
        <p>{model.description}</p>
        <p>Fournisseur : {PROVIDER_LABELS[model.provider]}</p>
        <p>{DESTINATION_SENTENCES[model.data_destination]}</p>
        <p>Coût indicatif : {formatCost(model)}</p>
      </div>
    </details>
  )
}
