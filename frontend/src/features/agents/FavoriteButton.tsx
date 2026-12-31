import { useState } from 'react'
import { setFavoriteAgent } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { Icon } from '../layout/Icon'
import { BUTTON } from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  orgId: string
  agent: { id: string; is_favorite: boolean }
  onChanged: () => void
}

/** Keeps an assistant on the first page, for this person only (spec 050, FR-2). */
export function FavoriteButton({ orgId, agent, onChanged }: Props) {
  const [isFavorite, setIsFavorite] = useState(agent.is_favorite)
  const [isBusy, setIsBusy] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)

  const change = async () => {
    if (isBusy) return
    setIsBusy(true)
    setRefusal(null)
    try {
      await setFavoriteAgent(orgId, agent.id, !isFavorite)
      setIsFavorite(!isFavorite)
      onChanged()
    } catch (error) {
      setRefusal(messageFor(codeOf(error)))
    } finally {
      setIsBusy(false)
    }
  }

  return (
    <>
      <button
        type="button"
        aria-pressed={isFavorite}
        aria-disabled={isBusy}
        onClick={() => void change()}
        className={BUTTON}
      >
        <Icon name="favorite" className={isFavorite ? 'size-4 fill-current' : 'size-4'} />
        Favori
      </button>
      {refusal !== null && (
        <p role="alert" className="basis-full text-danger">
          {refusal}
        </p>
      )}
    </>
  )
}
