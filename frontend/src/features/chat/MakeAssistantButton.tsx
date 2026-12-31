import { useContext } from 'react'
import { QUIET_BUTTON } from '../agents/styles'
import { MakeAssistantContext } from './makeAssistant'

/** From the request of this answer alone: the server never uses the answer nor the files. */
export function MakeAssistantButton({ messageId }: { messageId: string }) {
  const make = useContext(MakeAssistantContext)
  if (make === null) return null
  return (
    <button type="button" onClick={() => make(messageId)} className={QUIET_BUTTON}>
      Fais-en un assistant
    </button>
  )
}
