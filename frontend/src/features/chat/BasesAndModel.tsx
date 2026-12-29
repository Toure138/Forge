import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModelPicker } from './ModelPicker'
import type { useBasesAndModel } from './useBasesAndModel'

interface Props {
  choice: ReturnType<typeof useBasesAndModel>
  disabled: boolean
}

/** The bases of `useBasesAndModel`, before the first message of a conversation. */
export function BasesChoice({ choice, disabled }: Props) {
  return (
    <KnowledgeBasePicker
      state={choice.bases}
      selected={choice.chosen}
      onChange={choice.choose}
      disabled={disabled}
      optional={choice.hasFile}
    />
  )
}

/** Then the model, among those usable for these bases. */
export function ModelChoice({ choice: { usable }, disabled }: Props) {
  return (
    <ModelPicker
      state={usable.state}
      selected={usable.selected}
      onSelect={usable.select}
      disabled={disabled}
    />
  )
}
