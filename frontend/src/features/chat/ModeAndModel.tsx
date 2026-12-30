import type { ChoiceMode, Wanted } from '../../lib/api'
import { MODE_AGENTS, MODE_LABELS } from '../../lib/choice'
import { modelRefLabel } from '../../lib/models'
import { Icon } from '../layout/Icon'
import { useUsableModels } from './useUsableModels'

const MODES: readonly ChoiceMode[] = ['direct', 'question', 'analysis', 'mission']
/** The value of a choice left to Forge: never a mode nor a model. */
const AUTOMATIC = ''

interface Props {
  orgId: string
  /** The agents of Forge offered to this person. */
  agents: readonly string[]
  bases: readonly string[]
  wanted: Wanted
  onChange: (wanted: Wanted) => void
  disabled?: boolean
}

/**
 * The mode and the model of a request, both « Automatique » until the person says otherwise (spec
 * 038, FR-4). The models are those usable for this mode and these bases; the server decides again.
 */
export function ModeAndModel({ orgId, agents, bases, wanted, onChange, disabled }: Props) {
  const mode = wanted.mode ?? (bases.length > 0 ? 'question' : 'direct')
  const agent = MODE_AGENTS[mode]
  const { state } = useUsableModels(
    orgId,
    { kind: 'builtin', name: agent },
    mode === 'direct' ? undefined : bases,
  )
  const models = state.status === 'ready' ? state.models : []
  const known = models.some((model) => model.id === wanted.modelId)

  return (
    <div className="flex flex-wrap items-center gap-x-4 text-sm">
      <Choice
        label="Mode"
        value={wanted.mode ?? AUTOMATIC}
        disabled={disabled}
        // Another mode has other models.
        onChange={(value) =>
          onChange({ mode: MODES.find((one) => one === value) ?? null, modelId: null })
        }
        options={MODES.filter((one) => agents.includes(MODE_AGENTS[one])).map((one) => [
          one,
          MODE_LABELS[one],
        ])}
      />
      <Choice
        label="Modèle"
        value={known && wanted.modelId !== null ? wanted.modelId : AUTOMATIC}
        disabled={disabled}
        onChange={(value) => onChange({ ...wanted, modelId: value === AUTOMATIC ? null : value })}
        options={models.map((model) => [model.id, modelRefLabel(model)])}
      />
    </div>
  )
}

function Choice({ label, value, options, onChange, disabled }: {
  label: string
  value: string
  options: readonly (readonly [string, string])[]
  onChange: (value: string) => void
  disabled?: boolean
}) {
  return (
    <label className="flex max-w-full min-w-0 items-center gap-1.5">
      <span className="text-muted">{label}</span>
      <span className="relative min-w-0">
        <select
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className="min-h-11 w-full cursor-pointer appearance-none truncate rounded-lg bg-transparent pr-7 pl-2 font-medium hover:bg-control disabled:cursor-default disabled:opacity-60"
        >
          <option value={AUTOMATIC}>Automatique</option>
          {options.map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
        <Icon
          name="down"
          className="pointer-events-none absolute top-1/2 right-2 size-4 -translate-y-1/2"
        />
      </span>
    </label>
  )
}
