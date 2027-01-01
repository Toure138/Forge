import type { ActionCandidate, ForgeAction } from '../../lib/api'
import { FOUND_LABELS, NOT_ALLOWED, actionTitle } from '../../lib/forge'
import { useForgeNavigation } from '../../lib/forgeNavigation'
import { BUTTON, DARK_BUTTON } from '../agents/styles'
import { RegularTaskList } from '../regular/RegularTaskList'
import { type Refusal, useRefusalMessage } from './refusal'
import { useArrival } from './useArrival'

interface Props {
  orgId: string
  action: ForgeAction
  /** Something is on its way: nothing else can be asked. */
  busy: boolean
  /** Why the screen could not be opened. */
  refusal: Refusal | null
  /** `candidate`: the one chosen, when there are some. */
  onOpen: (candidate: ActionCandidate | null) => void
  /** « Décrire le besoin », when no workflow was found. */
  onDescribe: () => void
  onAnswer: () => void
}

const OPEN_LABELS = {
  make_workflow: 'Décrire le besoin',
  make_agent: "Ouvrir l'éditeur",
  open_screen: "Ouvrir l'écran",
} as const

/**
 * What the person may open instead of an answer (spec 040, FR-8 to FR-15). Nothing is launched,
 * saved nor paid by it: the screen asks for its own agreement. The names are written by people:
 * React text only.
 */
export function ActionCard({ orgId, action, busy, refusal, onOpen, onDescribe, onAnswer }: Props) {
  const navigation = useForgeNavigation()
  const refusalMessage = useRefusalMessage()
  const title = useArrival<HTMLHeadingElement>()
  const { kind, screen, candidates } = action
  // Spec 063 (FR-11): they are stopped here, without another screen.
  const isRegular = screen === 'regular_tasks'
  const offered = isRegular || screen === null || (navigation?.offers(screen) ?? false)
  const allowed = action.allowed && (kind === 'ask_agent' || isRegular || (navigation !== null && offered))
  const press = (act: () => void) => () => {
    if (!busy) act()
  }
  const quiet = 'aria-disabled:cursor-default aria-disabled:text-muted'

  return (
    <section aria-label="Action proposée" className="space-y-3 rounded-xl border border-edge p-4">
      <h3 ref={title} tabIndex={-1} className="scroll-my-6 font-semibold text-pretty outline-none">
        {allowed ? actionTitle(action) : NOT_ALLOWED}
      </h3>
      {allowed && candidates.length > 0 && (
        <ul className="space-y-2">
          {candidates.map((one) => (
            <li key={one.id}>
              <button
                type="button"
                aria-disabled={busy}
                onClick={press(() => onOpen(one))}
                className={`min-h-11 w-full cursor-pointer rounded-lg border border-line px-3.5 py-2.5 text-left wrap-anywhere hover:bg-control ${quiet}`}
              >
                <span className="font-semibold">{one.name}</span>{' '}
                <span className="text-sm text-muted">{FOUND_LABELS[one.kind]}</span>
                {one.detail !== '' && (
                  <span className="line-clamp-2 text-sm text-muted">{one.detail}</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
      {allowed && isRegular && <RegularTaskList orgId={orgId} />}
      {refusal !== null && (
        <p role="alert" className="text-pretty text-danger">
          {refusalMessage(refusal)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {allowed && !isRegular && kind in OPEN_LABELS && (
          <button
            type="button"
            aria-disabled={busy}
            onClick={press(() => onOpen(null))}
            className={`${DARK_BUTTON} aria-disabled:bg-control ${quiet}`}
          >
            {OPEN_LABELS[kind as keyof typeof OPEN_LABELS]}
          </button>
        )}
        {allowed && kind === 'launch' && candidates.length === 0 && (
          <button
            type="button"
            aria-disabled={busy}
            onClick={press(onDescribe)}
            className={`${DARK_BUTTON} aria-disabled:bg-control ${quiet}`}
          >
            {OPEN_LABELS.make_workflow}
          </button>
        )}
        <button
          type="button"
          aria-disabled={busy}
          onClick={press(onAnswer)}
          className={`${BUTTON} ${quiet}`}
        >
          Répondre ici
        </button>
      </div>
    </section>
  )
}
