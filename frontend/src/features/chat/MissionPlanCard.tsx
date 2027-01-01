import { type ReactNode, useId, useState } from 'react'
import type {
  ExpectedItem,
  MissionFinding,
  MissionUnderstanding,
  MissionView,
  Schedule,
} from '../../lib/api'
import { formatDeadline } from '../../lib/format'
import { CAUSE_LABELS, CLOSED_LABELS, expectedItemLabel } from '../../lib/missions'
import { DOCUMENTS_SENTENCES, formatSpending, modelRefLabel } from '../../lib/models'
import { here } from '../../lib/regularTasks'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { OpenMyDriveButton } from '../drive/OpenMyDriveButton'
import { ScheduleFields } from '../regular/ScheduleFields'
import { KIND_NAMES } from '../workflows/useExport'
import { MissionTasks } from './MissionTasks'
import { type Refusal, useRefusalMessage } from './refusal'
import { useArrival } from './useArrival'

interface Props {
  mission: MissionView
  busy: 'approving' | 'refusing' | 'replacing' | null
  /** Why the last answer was refused; the plan still waits. */
  refusal: Refusal | null
  /** `regular`: the plan is then done again at these dates (spec 063). */
  onApprove: (regular: Schedule | null) => void
  onRefuse: () => void
}

/**
 * The plan of a Mission (spec 033, FR-6, FR-11): what was understood, the tasks in their order, and
 * what an approval agrees to. All of it was written by a model, except the offer: React text only.
 * The focus comes here when it appears.
 */
export function MissionPlanCard({ mission, busy, refusal, onApprove, onRefuse }: Props) {
  const titleId = useId()
  const costId = useId()
  const refusalMessage = useRefusalMessage()
  const title = useArrival<HTMLHeadingElement>()
  const { offer } = mission
  const [rhythm, setRhythm] = useState(mission.can_be_regular ? mission.regular : null)

  return (
    <section
      aria-labelledby={titleId}
      className="space-y-5 rounded-lg border border-edge p-4 split:p-5"
    >
      <div>
        <h3
          id={titleId}
          ref={title}
          tabIndex={-1}
          className="scroll-my-10 text-xl leading-snug font-bold outline-none"
        >
          Plan à approuver
        </h3>
        <p className="mt-1 text-sm text-muted">
          Valable jusqu'à {formatDeadline(mission.expires_at)}
        </p>
      </div>

      {mission.understanding !== null && <Understood of={mission.understanding} />}

      <Expected items={mission.expected_items} />
      {mission.slides && <p>Résultat sous forme de présentation</p>}
      {mission.deposit !== null && (
        <p>{KIND_NAMES[mission.deposit]} : à confirmer avec le résultat</p>
      )}
      {mission.emails && <p>Courriels : à confirmer avec le résultat</p>}

      <div>
        <h4 className="mb-2 font-semibold">Tâches</h4>
        <MissionTasks label="Tâches du plan" tasks={mission.tasks} />
      </div>

      <NotPossible mission={mission} />

      {offer !== null && (
        <dl className="grid gap-x-6 gap-y-4 split:grid-cols-2">
          {offer.knowledge_bases.length > 0 && (
            <Fact term="Bases">
              <dd className="wrap-anywhere">
                {offer.knowledge_bases.map((b) => b.name).join(', ')}
              </dd>
            </Fact>
          )}
          <Fact term={offer.models.length > 1 ? 'Modèles' : 'Modèle'}>
            {offer.models.map((model) => (
              <dd key={model.id} className="break-words">
                {modelRefLabel(model)}
              </dd>
            ))}
            {[...new Set(offer.models.map((model) => model.provider))].map((provider) => (
              <dd key={provider} className="text-sm text-muted">
                {DOCUMENTS_SENTENCES[provider]}
              </dd>
            ))}
          </Fact>
          <Fact term="Limites">
            <dd>
              {offer.max_documents} {offer.max_documents > 1 ? 'documents' : 'document'},{' '}
              {offer.max_minutes} minutes
            </dd>
          </Fact>
          <Fact term="Coût">
            <dd id={costId} className="font-semibold">
              {formatSpending(offer.max_cost_usd)} au plus{rhythm !== null && ' chaque fois'}
            </dd>
          </Fact>
        </dl>
      )}

      {offer !== null && rhythm !== null && (
        <ScheduleFields rhythm={rhythm} disabled={busy !== null} onChange={setRhythm} />
      )}
      {mission.regular !== null && !mission.can_be_regular && (
        <p className="text-pretty text-warn">
          Ce plan ne peut pas se refaire tout seul : il utilise le web, vos services ou des envois.
        </p>
      )}

      {refusal !== null && (
        <p role="alert" className="text-pretty text-danger">
          {refusalMessage(refusal, offer?.model.display_name)}
        </p>
      )}
      {offer === null && (
        <p className="text-warn">
          {/* The plan of a method is never corrected (spec 039). */}
          Ce plan ne peut plus être approuvé. Refusez-le
          {mission.from_method === null && ', ou écrivez une correction'}.
        </p>
      )}

      {/* `aria-disabled` while the answer is sent: a disabled button would lose the focus. */}
      <div className="flex flex-wrap gap-2">
        {offer !== null && (
          <button
            type="button"
            aria-disabled={busy !== null}
            aria-describedby={costId}
            onClick={() => busy === null && onApprove(rhythm === null ? null : here(rhythm))}
            className={DARK_BUTTON}
          >
            {rhythm === null ? 'Approuver et lancer' : 'Lancer et répéter'}
          </button>
        )}
        {offer !== null && rhythm !== null && (
          <button
            type="button"
            aria-disabled={busy !== null}
            aria-describedby={costId}
            onClick={() => busy === null && onApprove(null)}
            className={BUTTON}
          >
            Lancer une seule fois
          </button>
        )}
        <button
          type="button"
          aria-disabled={busy !== null}
          onClick={() => busy === null && onRefuse()}
          className={BUTTON}
        >
          Refuser
        </button>
      </div>
    </section>
  )
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="min-w-0 space-y-1">
      <dt className="font-semibold">{term}</dt>
      {children}
    </div>
  )
}

/** FR-6: the parts apart, so that a wrong one is seen. */
export function Understood({ of }: { of: MissionUnderstanding }) {
  const parts: [string, readonly string[]][] = [
    ['Objectif', [of.goal]],
    ['Résultat rendu', [of.deliverable]],
    ['Contraintes', of.constraints],
    ['Supposé', of.assumptions],
    ['Manque', of.missing],
  ]
  return (
    <dl aria-label="Ce que Forge a compris" className="space-y-3">
      {parts.map(
        ([term, sentences]) =>
          sentences.length > 0 && (
            <Fact key={term} term={term}>
              {sentences.map((sentence, place) => (
                <dd key={place} className="wrap-anywhere text-pretty">
                  {sentence}
                </dd>
              ))}
            </Fact>
          ),
      )}
    </dl>
  )
}

/** Spec 034 (FR-7): what the result must hold. */
function Expected({ items }: { items: readonly ExpectedItem[] }) {
  const titleId = useId()
  if (items.length === 0) return null
  return (
    <div>
      <h4 id={titleId} className="font-semibold">
        Attendu
      </h4>
      <Sentences titleId={titleId} sentences={items.map(expectedItemLabel)} />
    </div>
  )
}

/** Spec 034 (FR-10): each expected item that has no sure answer, and why. */
export function Missing({
  findings,
  expected,
}: {
  findings: readonly MissionFinding[]
  expected: readonly ExpectedItem[]
}) {
  const titleId = useId()
  if (findings.length === 0) return null
  return (
    <div>
      <h4 id={titleId} className="font-semibold">
        À compléter ou à vérifier
      </h4>
      <Sentences
        titleId={titleId}
        sentences={findings.map(({ item, cause }) => {
          const about = item === null ? undefined : expected[item]
          return `${about?.text ?? 'Le texte'} : ${CAUSE_LABELS[cause]}`
        })}
      />
    </div>
  )
}

/** FR-9: what no capability of Forge can do, and the services closed for now (spec 044, FR-2). */
export function NotPossible({ mission: { not_possible, closed } }: { mission: MissionView }) {
  return (
    <>
      <Unknown sentences={not_possible} />
      {closed.length > 0 && (
        <div className="space-y-2 text-warn">
          <ul aria-label="Services non utilisés" className="space-y-1">
            {closed.map((reason) => (
              <li key={reason} className="text-pretty">
                {CLOSED_LABELS[reason]}
              </li>
            ))}
          </ul>
          {closed.some((reason) => reason.endsWith('_not_authorized')) && <OpenMyDriveButton />}
        </div>
      )}
    </>
  )
}

function Unknown({ sentences }: { sentences: readonly string[] }) {
  const titleId = useId()
  if (sentences.length === 0) return null
  return (
    <div className="text-warn">
      <h4 id={titleId} className="font-semibold">
        Forge ne sait pas encore
      </h4>
      <Sentences titleId={titleId} sentences={sentences} />
    </div>
  )
}

function Sentences({ titleId, sentences }: { titleId: string; sentences: readonly string[] }) {
  return (
    <ul aria-labelledby={titleId} className="mt-1 list-disc space-y-1 pl-5">
      {sentences.map((sentence, place) => (
        <li key={place} className="wrap-anywhere text-pretty">
          {sentence}
        </li>
      ))}
    </ul>
  )
}
