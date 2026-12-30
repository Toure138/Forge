import { useId, useState } from 'react'
import type { ChoiceView, Wanted } from '../../lib/api'
import { MODE_LABELS, RULE_SENTENCES, choiceSentence } from '../../lib/choice'
import { modelRefLabel } from '../../lib/models'
import { BUTTON } from '../agents/styles'
import { MoreAbout } from '../layout/MoreAbout'
import { ModeAndModel } from './ModeAndModel'

interface Props {
  orgId: string
  agents: readonly string[]
  choice: ChoiceView
  bases: { ids: readonly string[]; names: readonly string[] }
  /** The same request, in another conversation. */
  onRedo: (wanted: Wanted) => void
}

/** What a person chose in a choice; the rest stays automatic. */
function wantedOf({ mode, mode_by, model, model_by }: ChoiceView): Wanted {
  return {
    mode: mode_by === 'person' ? mode : null,
    modelId: model_by === 'person' ? model.id : null,
  }
}

/**
 * How Forge treats the request, in one line (spec 038, FR-3), why under « Détails », and
 * « Changer » (FR-4). The names of the bases are untrusted: plain text.
 */
export function ChoiceLine({ orgId, agents, choice, bases, onRedo }: Props) {
  const before = wantedOf(choice)
  const [isOpen, setIsOpen] = useState(false)
  const [wanted, setWanted] = useState(before)
  const panelId = useId()
  const { mode, suggested } = choice
  const unchanged = wanted.mode === before.mode && wanted.modelId === before.modelId

  return (
    <div className="space-y-1.5">
      <p className="wrap-anywhere">{choiceSentence(choice)}</p>
      {bases.names.length > 0 && (
        <p className="wrap-anywhere">
          {mode === 'direct' ? 'Bases non lues' : 'Bases'} : {bases.names.join(', ')}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <button
          type="button"
          aria-expanded={isOpen}
          aria-controls={isOpen ? panelId : undefined}
          onClick={() => setIsOpen(!isOpen)}
          className="min-h-11 cursor-pointer underline hover:text-ink"
        >
          Changer
        </button>
        {suggested !== null && (
          <button
            type="button"
            onClick={() => onRedo({ mode: suggested, modelId: before.modelId })}
            className="min-h-11 cursor-pointer underline hover:text-ink"
          >
            Aller plus loin : {MODE_LABELS[suggested]}
          </button>
        )}
        <MoreAbout about="ce choix" label="Détails">
          <p>{RULE_SENTENCES[choice.rule]}</p>
          <p>
            Modèle : {modelRefLabel(choice.model)}
            {choice.model_by === 'person' ? ', choisi par vous' : ''}
          </p>
        </MoreAbout>
      </div>
      {isOpen && (
        <div id={panelId} role="group" aria-label="Changer le mode ou le modèle" className="space-y-2">
          <ModeAndModel
            orgId={orgId}
            agents={agents}
            bases={bases.ids}
            wanted={wanted}
            onChange={setWanted}
          />
          <button
            type="button"
            aria-disabled={unchanged}
            onClick={() => !unchanged && onRedo(wanted)}
            className={`${BUTTON} text-ink aria-disabled:cursor-default aria-disabled:text-muted`}
          >
            Refaire dans une nouvelle discussion
          </button>
        </div>
      )}
    </div>
  )
}
