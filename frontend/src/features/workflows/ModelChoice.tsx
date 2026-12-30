import { useId } from 'react'
import type { ModelRef } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { DOCUMENTS_SENTENCES, modelRefLabel } from '../../lib/models'
import { FIELD } from '../agents/styles'
import type { UsableModelsState } from '../chat/useUsableModels'

interface Props {
  state: UsableModelsState
  /** The model of what is shown; none when the default cannot be used. */
  current?: ModelRef
  /** The model shown as chosen. */
  value: string | null
  disabled?: boolean
  /** Whose words a refusal has. */
  purpose?: 'workflow' | 'method'
  onChange: (modelId: string) => void
}

/** One model for the whole run (018, FR-13), and who receives the texts. */
export function ModelChoice({
  state,
  current,
  value,
  disabled,
  purpose = 'workflow',
  onChange,
}: Props) {
  const id = useId()
  const listed = state.status === 'ready' ? state.models : []
  // Kept while the others are read, or if it can no longer be used: never replaced by itself.
  const missing = current !== undefined && !listed.some((model) => model.id === current.id)
  const models = missing ? [current, ...listed] : listed
  const provider = models.find((model) => model.id === value)?.provider

  if (models.length === 0 && state.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(state.code, { purpose })}
      </p>
    )
  }
  if (models.length === 0) {
    return (
      <p className="text-muted">
        {state.status === 'loading' ? 'Chargement des modèles…' : 'Aucun modèle à proposer.'}
      </p>
    )
  }
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-semibold">
        Modèle
      </label>
      <select
        id={id}
        value={value ?? ''}
        disabled={disabled}
        aria-describedby={`${id}-provider`}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      >
        {value === null && (
          <option value="" disabled>
            Choisissez un modèle
          </option>
        )}
        {models.map((model) => (
          <option key={model.id} value={model.id}>
            {modelRefLabel(model)}
          </option>
        ))}
      </select>
      <p id={`${id}-provider`} className="mt-1.5 text-sm text-pretty text-muted">
        {provider !== undefined && DOCUMENTS_SENTENCES[provider]}
        {state.status === 'error' && ` ${messageFor(state.code)}`}
      </p>
    </div>
  )
}
