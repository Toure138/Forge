import { useId } from 'react'
import {
  type MethodDetail,
  setWorkflowSharing,
  shareWorkflow,
  unshareWorkflow,
} from '../../lib/api'
import type { Sharing } from '../../lib/agents'
import { messageFor } from '../../lib/errors'
import { ADMINISTRATORS_SEE } from '../../lib/workflows'
import { SharingSection, type SharingWords } from '../agents/SharingSection'
import { MISSIONS_MAY_STOP } from './methodWords'

const OTHERS_STAY = 'Les personnes ajoutées gardent leur accès.'
const EVERYONE_STAYS = "Le partage avec toute l'organisation ne change pas."

const WORDS: SharingWords = {
  reminder:
    'Les autres voient ses tâches, ses questions et les mots cherchés sur le web, jamais ses consignes. Ils la lancent avec leurs accès et leur budget.',
  guests: 'Sauf les Invités, qui ne peuvent pas lancer de méthode',
  everyone: (shared, others) => {
    if (shared) return "Toute l'organisation peut lancer cette méthode, sauf les Invités."
    const said = "Cette méthode n'est plus partagée avec toute l'organisation."
    return others ? `${said} ${OTHERS_STAY}` : said
  },
  added: (name) => `${name} peut lancer cette méthode.`,
  removed: (name, everyone) =>
    everyone
      ? `${name} n'est plus dans la liste. ${EVERYONE_STAYS}`
      : `${name} ne peut plus lancer cette méthode.`,
  warning: (from, rest) =>
    rest
      ? `${MISSIONS_MAY_STOP} ${from === 'everyone' ? OTHERS_STAY : EVERYONE_STAYS}`
      : MISSIONS_MAY_STOP,
  refusal: (code) => messageFor(code, { purpose: 'method' }),
}

/** FR-13: once more, before anyone gets it. */
const FROM_CONFIDENTIAL: SharingWords = {
  ...WORDS,
  precaution: {
    title: 'Avez-vous relu tous les textes ?',
    text: "Cette méthode vient d'une mission qui pouvait lire une base confidentielle. Vérifiez qu'aucun texte n'en dit quelque chose.",
    confirm: "J'ai tout relu, partager",
    cancel: "Relire d'abord",
  },
}

/** Who may launch a method of mine (spec 039, FR-12), once it is saved: as for a workflow. */
export function MethodSharing({
  orgId,
  method,
  onChange,
}: {
  orgId: string
  method: MethodDetail
  onChange: (sharing: Partial<Sharing>) => void
}) {
  const titleId = useId()
  const { id, confidential } = method
  return (
    <section aria-labelledby={titleId} className="mt-10 border-t border-line pt-6">
      <h2 id={titleId} className="mb-4 text-xl leading-snug font-bold">
        Partage
      </h2>
      <SharingSection
        sharing={method}
        words={confidential ? FROM_CONFIDENTIAL : WORDS}
        calls={{
          setEveryone: async (shared) => {
            await setWorkflowSharing(orgId, id, shared, confidential && shared)
            return { shared_with_organization: shared }
          },
          add: (email) => shareWorkflow(orgId, id, email, confidential),
          remove: (userId) => unshareWorkflow(orgId, id, userId),
        }}
        onChange={onChange}
      />
      <p className="mt-6 text-sm text-pretty text-muted">{ADMINISTRATORS_SEE}</p>
    </section>
  )
}
