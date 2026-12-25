import { useId } from 'react'
import {
  type WorkflowDetail,
  setWorkflowSharing,
  shareWorkflow,
  unshareWorkflow,
} from '../../lib/api'
import type { Sharing } from '../../lib/agents'
import { messageFor } from '../../lib/errors'
import { ADMINISTRATORS_SEE, RUNS_MAY_STOP } from '../../lib/workflows'
import { SharingSection, type SharingWords } from '../agents/SharingSection'

const OTHERS_STAY = 'Les personnes ajoutées gardent leur accès.'
const EVERYONE_STAYS = "Le partage avec toute l'organisation ne change pas."

const WORDS: SharingWords = {
  reminder:
    'Partager ce workflow ne donne aucun droit sur ses bases. Chacun utilise les siens, et son propre budget.',
  guests: 'Sauf les Invités, qui ne peuvent pas lancer de workflow',
  everyone: (shared, others) => {
    if (shared) return "Toute l'organisation peut lancer ce workflow, sauf les Invités."
    const said = "Ce workflow n'est plus partagé avec toute l'organisation."
    return others ? `${said} ${OTHERS_STAY}` : said
  },
  added: (name) => `${name} peut lancer ce workflow.`,
  removed: (name, everyone) =>
    everyone
      ? `${name} n'est plus dans la liste. ${EVERYONE_STAYS}`
      : `${name} ne peut plus lancer ce workflow.`,
  warning: (from, rest) =>
    rest ? `${RUNS_MAY_STOP} ${from === 'everyone' ? OTHERS_STAY : EVERYONE_STAYS}` : RUNS_MAY_STOP,
  refusal: (code) => messageFor(code, { purpose: 'workflow' }),
}

/**
 * Who may launch a workflow of mine (spec 020, FR-1 to FR-3), once it is saved. Whether someone did
 * is never told (FR-9): the warning before a withdrawal is always the same.
 */
export function WorkflowSharing({
  orgId,
  workflow,
  onChange,
}: {
  orgId: string
  workflow: WorkflowDetail
  onChange: (sharing: Partial<Sharing>) => void
}) {
  const titleId = useId()
  return (
    <section aria-labelledby={titleId} className="mt-10 border-t border-line pt-6">
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Partage
      </h2>
      <p className="mt-1 mb-4 text-pretty text-muted">
        Chaque changement s'applique tout de suite, sans « Enregistrer ».
      </p>
      <SharingSection
        sharing={workflow}
        words={WORDS}
        calls={{
          setEveryone: async (shared) => {
            await setWorkflowSharing(orgId, workflow.id, shared)
            return { shared_with_organization: shared }
          },
          add: (email) => shareWorkflow(orgId, workflow.id, email),
          remove: (userId) => unshareWorkflow(orgId, workflow.id, userId),
        }}
        onChange={onChange}
      />
      <p className="mt-6 text-sm text-pretty text-muted">{ADMINISTRATORS_SEE}</p>
    </section>
  )
}
