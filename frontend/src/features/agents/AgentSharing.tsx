import {
  type ConfiguredAgentDetail,
  shareConfiguredAgent,
  unshareConfiguredAgent,
  updateConfiguredAgent,
} from '../../lib/api'
import type { Sharing } from '../../lib/agents'
import { messageFor } from '../../lib/errors'
import { SharingSection, type SharingWords } from './SharingSection'

const WORDS: SharingWords = {
  reminder: 'Partager cet assistant ne donne accès à aucune de ses bases.',
  guests: 'Sauf les Invités, à ajouter un par un',
  everyone: (shared) =>
    shared
      ? "Toute l'organisation peut utiliser cet assistant, sauf les Invités."
      : "Cet assistant n'est plus partagé avec toute l'organisation.",
  added: (name) => `${name} peut utiliser cet assistant.`,
  removed: (name, everyone) =>
    everyone
      ? `${name} n'est plus dans la liste. Le partage avec toute l'organisation ne change pas.`
      : `${name} ne peut plus utiliser cet assistant.`,
  refusal: (code) => messageFor(code),
}

/** Who may use an agent of mine (spec 009, FR-6 to FR-8). */
export function AgentSharing({
  orgId,
  agent,
  onChange,
}: {
  orgId: string
  agent: ConfiguredAgentDetail
  onChange: (sharing: Partial<Sharing>) => void
}) {
  return (
    <SharingSection
      sharing={agent}
      words={WORDS}
      calls={{
        setEveryone: async (shared) => {
          const { shared_with_organization, shares } = await updateConfiguredAgent(
            orgId,
            agent.id,
            { shared_with_organization: shared },
          )
          return { shared_with_organization, shares }
        },
        add: (email) => shareConfiguredAgent(orgId, agent.id, email),
        remove: (userId) => unshareConfiguredAgent(orgId, agent.id, userId),
      }}
      onChange={onChange}
    />
  )
}
