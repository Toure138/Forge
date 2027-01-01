import { type ReactNode, useContext } from 'react'
import { ACCEPT_ATTRIBUTE } from '../../lib/knowledgeBases'
import { BUTTON } from '../agents/styles'
import { Icon, type IconName } from '../layout/Icon'
import { ChatDraftContext } from './chatDraft'

/** More would make a list to read: they are all in « Mes assistants ». */
const MOST_FAVORITES = 5

interface Props {
  /** Null: this person makes none. */
  onMake: (() => void) | null
  /** Null: this person attaches none. */
  onChooseFiles: ((files: File[]) => void) | null
  /** « Applications » (spec 051); null: this person has no such screen. */
  onApplications: (() => void) | null
  /** The assistant being made, to take up again. */
  waiting: { name: string; resume: () => void } | null
}

/** What may be done first, in one gesture (spec 050, FR-1, FR-2). Names are untrusted: plain text. */
export function HomeChoices({ onMake, onChooseFiles, onApplications, waiting }: Props) {
  const draft = useContext(ChatDraftContext)
  const favorites = draft?.agents.filter((agent) => agent.isFavorite).slice(0, MOST_FAVORITES) ?? []
  return (
    <div className="@container mt-6 space-y-4">
      <div className="grid gap-2.5 @min-[34rem]:grid-flow-col @min-[34rem]:auto-cols-fr">
        {onMake !== null && (
          <button type="button" onClick={onMake} className={CHOICE}>
            <Face icon="agents">Créer mon assistant</Face>
          </button>
        )}
        {onChooseFiles !== null && (
          <label
            className={`${CHOICE} relative has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
          >
            <Face icon="attach">Poser une question sur un fichier</Face>
            <input
              type="file"
              multiple
              accept={ACCEPT_ATTRIBUTE}
              className="sr-only"
              onChange={(e) => {
                const input = e.currentTarget
                if (input.files !== null) onChooseFiles(Array.from(input.files))
                input.value = ''
              }}
            />
          </label>
        )}
        {onApplications !== null && (
          <button type="button" onClick={onApplications} className={CHOICE}>
            <Face icon="applications">Utiliser une application</Face>
          </button>
        )}
      </div>
      {(waiting !== null || favorites.length > 0) && (
        <ul aria-label="Mes assistants" className="flex flex-wrap justify-center gap-2">
          {waiting !== null && (
            <li className="max-w-full">
              <button type="button" onClick={waiting.resume} className={CHIP}>
                Reprendre « {waiting.name} »
              </button>
            </li>
          )}
          {favorites.map((agent) => (
            <li key={agent.key} className="max-w-full">
              <button
                type="button"
                onClick={() => draft?.choose(agent.key, 'field')}
                className={CHIP}
              >
                <Icon name="favorite" className="size-3.5 fill-current" />
                {agent.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

const CHOICE =
  'flex min-h-14 cursor-pointer items-center gap-3 rounded-xl border border-edge bg-field px-4 py-2.5 text-left leading-snug font-semibold text-pretty hover:bg-control'
const CHIP = `${BUTTON} max-w-full whitespace-normal wrap-anywhere`

function Face({ icon, children }: { icon: IconName; children: ReactNode }) {
  return (
    <>
      <Icon name={icon} className="size-5 text-muted" />
      {children}
    </>
  )
}
