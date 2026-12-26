import { useId } from 'react'
import { BUTTON } from '../agents/styles'
import { StepList } from './StepList'
import { WorkflowFrame } from './WorkflowFrame'
import { EXAMPLES, type WorkflowExample } from './examples'

interface Props {
  /** « Décrire votre besoin » (spec 021). */
  onDescribe: () => void
  /** « Partir de zéro ». */
  onBlank: () => void
  onChoose: (example: WorkflowExample) => void
  onBack: () => void
}

/**
 * What a new workflow starts from: a need that is described (spec 021), nothing, or a copy of an
 * example (spec 019). All of an example is shown before it is chosen, its paid steps too; nothing here is asked to the server.
 */
export function WorkflowExamples({ onDescribe, onBlank, onChoose, onBack }: Props) {
  return (
    <WorkflowFrame title="Créer un workflow" takesFocus onBack={onBack}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button type="button" onClick={onDescribe} className={BUTTON}>
          Décrire votre besoin
        </button>
        <p className="text-pretty text-muted">Un modèle d'IA vous propose les étapes. Payant.</p>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <button type="button" onClick={onBlank} className={BUTTON}>
          Partir de zéro
        </button>
        <p className="text-pretty text-muted">Vous choisissez et écrivez chaque étape.</p>
      </div>
      <h2 className="mt-10 text-xl leading-snug font-bold">Exemples</h2>
      <p className="mt-1 text-pretty text-muted">
        Choisir un exemple est gratuit et n'enregistre rien. Une étape payante utilise un modèle
        d'IA : le coût maximal s'affichera avant le lancement.
      </p>
      <div className="mt-6 space-y-6">
        {EXAMPLES.map((example) => (
          <Example key={example.id} example={example} onChoose={() => onChoose(example)} />
        ))}
      </div>
    </WorkflowFrame>
  )
}

function Example({ example, onChoose }: { example: WorkflowExample; onChoose: () => void }) {
  const nameId = useId()
  const { name, description, suited_base, steps } = example
  const questions = steps.flatMap((step) => (step.block === 'ask' ? step.questions : []))
  return (
    <article
      aria-labelledby={nameId}
      className="space-y-4 rounded-lg border border-line p-4 split:p-5"
    >
      <div>
        <h3 id={nameId} className="text-lg leading-snug font-bold">
          {name}
        </h3>
        <p className="mt-1 text-pretty">{description}</p>
        <p className="mt-1 text-pretty">
          <span className="text-muted">Base qui convient :</span> {suited_base}
        </p>
      </div>
      <div className="space-y-2">
        <h4 className="font-semibold">Étapes</h4>
        <StepList steps={steps} showPaid />
      </div>
      {questions.length === 0 ? (
        <p className="text-muted">Aucune question au lancement.</p>
      ) : (
        <div className="space-y-2">
          <h4 className="font-semibold">Questions au lancement</h4>
          <ul aria-label="Questions au lancement" className="space-y-1 text-pretty">
            {questions.map(({ text, required }) => (
              <li key={text}>
                {text}
                {!required && <span className="text-muted"> (facultative)</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <button type="button" onClick={onChoose} className={BUTTON}>
        Utiliser cet exemple {/* Its name is just above; a screen reader hears each button alone. */}
        <span className="sr-only">: {name}</span>
      </button>
    </article>
  )
}
