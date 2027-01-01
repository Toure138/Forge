import { useContext } from 'react'
import { useForgeNavigation } from '../../lib/forgeNavigation'
import { SMALL_BUTTON } from '../agents/styles'
import { ChatDraftContext } from './chatDraft'
import { useToolServerChoices } from './useToolServerChoices'

/** Without accents nor case, its words apart. */
function wordsOf(text: string): string {
  const plain = text.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase()
  return ` ${plain.replace(/[^\p{L}\p{N}]+/gu, ' ').trim()} `
}

/**
 * The applications that the message names (spec 058, FR-6), from what is written alone: no model is
 * asked, and nothing leaves before « Envoyer ». « Forge » does not use them; « Assistant » does.
 */
export function NamedApplication({ orgId, text }: { orgId: string; text: string }) {
  const draft = useContext(ChatDraftContext)
  const openApplications = useForgeNavigation()?.openApplications
  const isOffered = draft?.agents.some((agent) => agent.key === 'assistant') ?? false
  const { servers } = useToolServerChoices(orgId, isOffered && text.trim() !== '')
  if (draft === null) return null
  const said = wordsOf(text)
  const named = servers.filter(({ name }) => wordsOf(name).trim() !== '' && said.includes(wordsOf(name)))
  if (named.length === 0) return null
  return (
    <div className="mb-2 flex flex-wrap gap-2">
      {named.map(({ id, name, connection }) => {
        const isReady = connection === null || connection === 'connected'
        if (!isReady && openApplications === undefined) return null
        return (
          <button
            key={id}
            type="button"
            className={`${SMALL_BUTTON} max-w-full`}
            onClick={() => {
              // This field goes before its next effect.
              draft.memory.keepText(text)
              if (!isReady) {
                openApplications?.()
                return
              }
              draft.memory.askServer(id)
              draft.choose('assistant', 'field')
            }}
          >
            <span className="truncate">{isReady ? `Utiliser ${name}` : `Connecter ${name}`}</span>
          </button>
        )
      })}
    </div>
  )
}
