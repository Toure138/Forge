import { Icon } from '../layout/Icon'
import { MENU_CHOICE, PopMenu } from './PopMenu'
import { MAIN_BUTTON } from './styles'

interface Props {
  onAgent: () => void
  /** Null without `workflows:use`: an agent is then the only choice, made at once. */
  onWorkflow: (() => void) | null
}

/** « Créer » (spec 018, FR-1): an agent, or a workflow. */
export function CreateMenu({ onAgent, onWorkflow }: Props) {
  if (onWorkflow === null) {
    return (
      <button type="button" onClick={onAgent} className={MAIN_BUTTON}>
        Créer
      </button>
    )
  }
  return (
    <PopMenu
      button={
        <>
          Créer
          <Icon name="down" />
        </>
      }
      buttonClass={MAIN_BUTTON}
      label="Que voulez-vous créer ?"
    >
      {() => (
        <>
          <button type="button" onClick={onAgent} className={MENU_CHOICE}>
            <span className="block font-semibold">Assistant simple</span>{' '}
            <span className="block text-sm text-pretty text-muted">
              Il répond à vos questions à partir de vos documents.
            </span>
          </button>
          <button type="button" onClick={onWorkflow} className={MENU_CHOICE}>
            <span className="block font-semibold">Workflow</span>{' '}
            <span className="block text-sm text-pretty text-muted">
              Il refait la même tâche, étape par étape.
            </span>
          </button>
        </>
      )}
    </PopMenu>
  )
}
