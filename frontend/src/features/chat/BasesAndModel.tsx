import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModelPicker } from './ModelPicker'
import type { useBasesAndModel } from './useBasesAndModel'

interface Props {
  choice: ReturnType<typeof useBasesAndModel>
  disabled: boolean
}

/** The choices of `useBasesAndModel`, before the first message of a conversation. */
export function BasesAndModel({ choice, disabled }: Props) {
  const { bases, chosen, choose, usable } = choice
  return (
    <>
      <KnowledgeBasePicker
        state={bases}
        selected={chosen}
        onChange={choose}
        disabled={disabled}
        optional={choice.hasFile}
      />
      <ModelPicker
        state={usable.state}
        selected={usable.selected}
        onSelect={usable.select}
        disabled={disabled}
      />
    </>
  )
}
