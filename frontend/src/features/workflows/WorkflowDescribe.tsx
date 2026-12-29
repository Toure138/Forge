import { type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react'
import type { ModelProvider, ProposalModel, WorkflowProposal } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatSpending, modelRefLabel } from '../../lib/models'
import { BUTTON, DARK_BUTTON, FIELD } from '../agents/styles'
import { MoreAbout } from '../layout/MoreAbout'
import { TextField } from './TextField'
import { WorkflowFrame } from './WorkflowFrame'
import { type RequestState, useProposal } from './useProposal'

const NEED_MAX = 4000

/** What the person wrote and chose: kept by the screen around, only as long as it is open. */
export interface Need {
  text: string
  /** Null: the organization's default. */
  modelId: string | null
}

interface Props {
  orgId: string
  need: Need
  /** `spending:manage`: what to do about a limit depends on it. */
  canManageSpending: boolean
  onNeed: (need: Need) => void
  onProposal: (proposal: WorkflowProposal) => void
  onExamples: () => void
  /** « Partir de zéro ». */
  onBlank: () => void
}

const NEED_SENTENCES: Readonly<Record<ModelProvider, string>> = {
  anthropic: 'Votre texte sera envoyé à Anthropic.',
  google_genai: 'Votre texte sera envoyé à Google.',
  openai: 'Votre texte sera envoyé à OpenAI.',
  ollama: "Votre texte restera sur l'infrastructure de la plateforme.",
}

type Mistake = { at: 'need' | 'model'; message: string }

/**
 * « Décrire votre besoin » (spec 021): a text, the model that receives it and the most it can cost.
 * Nothing is sent before the button. The answer opens the editor, or says here what is missing or
 * why it cannot be done; the text stays.
 */
export function WorkflowDescribe({
  orgId,
  need,
  canManageSpending,
  onNeed,
  onProposal,
  onExamples,
  onBlank,
}: Props) {
  const { options, reload, state, ask, stop } = useProposal(orgId, onProposal)
  const [mistake, setMistake] = useState<Mistake | null>(null)
  const root = useRef<HTMLDivElement>(null)
  const send = useRef<HTMLButtonElement>(null)

  // The answer, or why there is none, takes the focus; so does the field to correct.
  useLayoutEffect(() => {
    root.current?.querySelector<HTMLElement>('[data-answer]')?.focus()
  }, [state])
  useLayoutEffect(() => {
    if (mistake !== null) root.current?.querySelector<HTMLElement>('[data-failure]')?.focus()
  }, [mistake])

  const models = options.status === 'ready' ? options.models : []
  const wanted = need.modelId ?? (options.status === 'ready' ? options.defaultModelId : null)
  // One that can no longer be used is never replaced by itself (FR-4).
  const chosen = models.find(({ model }) => model.id === wanted)
  const asking = state.status === 'asking'

  const onSend = () => {
    if (asking) return
    const text = need.text.trim()
    if (text === '') return setMistake({ at: 'need', message: 'Décrivez votre besoin.' })
    if ([...text].length > NEED_MAX) {
      return setMistake({ at: 'need', message: 'Raccourcissez votre texte.' })
    }
    if (chosen === undefined) return setMistake({ at: 'model', message: 'Choisissez un modèle.' })
    setMistake(null)
    // From now on, this model or none, even if the default changes.
    onNeed({ ...need, modelId: chosen.model.id })
    void ask({ need: text, model_id: chosen.model.id, max_cost_usd: chosen.max_cost_usd })
  }
  const onStop = () => {
    stop()
    send.current?.focus() // « Arrêter » goes away
  }
  const words = (code: string) =>
    messageFor(code, {
      purpose: 'proposal',
      spending: state.status === 'refused' ? (state.spending ?? undefined) : undefined,
      canManageSpending,
    })
  const others = <OtherStarts onExamples={onExamples} onBlank={onBlank} />

  return (
    <WorkflowFrame
      title="Décrire votre besoin"
      takesFocus
      onBack={onExamples}
      backLabel="Retour aux exemples"
    >
      <div ref={root} className="space-y-8">
        <Answer state={state}>{others}</Answer>
        <MoreAbout about="la proposition">
          <p>
            Écrivez ce que vous voulez obtenir. Un modèle d'IA vous propose les étapes d'un workflow,
            que vous relisez et corrigez. Rien n'est enregistré ni lancé sans vous.
          </p>
        </MoreAbout>
        {/* What is typed while asking would not be sent. */}
        <fieldset disabled={asking} className="min-w-0 space-y-6">
          <div>
            <TextField
              label="Votre besoin"
              value={need.text}
              max={NEED_MAX}
              keepsAll
              rows={7}
              hint="Exemple : Je veux comparer nos contrats de nettoyage. Relevez le préavis et les pénalités de chacun, puis faites un tableau avec une ligne par contrat."
              error={mistake?.at === 'need' ? mistake.message : null}
              onChange={(text) => {
                onNeed({ ...need, text })
                setMistake(null)
              }}
            />
            <p className="mt-3 text-pretty">N'écrivez rien de secret ici.</p>
          </div>
          {options.status === 'loading' && <p className="text-muted">Chargement des modèles…</p>}
          {options.status === 'error' && (
            <div className="space-y-3">
              <p role="alert" className="text-danger">
                {words(options.code)}
              </p>
              <button type="button" onClick={reload} className={BUTTON}>
                Réessayer
              </button>
            </div>
          )}
          {options.status === 'ready' && models.length === 0 && (
            <p className="text-pretty text-warn">{words('no_usable_model')}</p>
          )}
          {models.length > 0 && (
            <ModelChoice
              models={models}
              chosen={chosen}
              error={mistake?.at === 'model' ? mistake.message : null}
              onChange={(modelId) => {
                onNeed({ ...need, modelId })
                setMistake(null)
              }}
            />
          )}
        </fieldset>
        <div className="space-y-4 border-t border-line pt-6">
          {chosen !== undefined && (
            <p className="text-pretty">
              Coût maximal : {formatSpending(chosen.max_cost_usd)}. La demande est payée même si vous
              n'obtenez aucune proposition ; ce qui n'a pas servi vous est rendu.
            </p>
          )}
          <p role="status" className="text-pretty">
            {asking && 'Votre proposition se prépare. Cela peut prendre 5 minutes au plus.'}
            {state.status === 'stopped' &&
              'Demande arrêtée. Ce que le modèle a utilisé est compté sur votre budget.'}
          </p>
          {state.status === 'refused' && (
            <p role="alert" tabIndex={-1} data-answer="" className="text-pretty text-danger outline-none">
              {words(state.code)}
            </p>
          )}
          {models.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {/* Never `disabled`: it would lose the focus while the answer is prepared. */}
              <button
                ref={send}
                type="button"
                aria-disabled={asking}
                onClick={onSend}
                className={`${DARK_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
              >
                {chosen === undefined
                  ? 'Envoyer'
                  : `Envoyer (${formatSpending(chosen.max_cost_usd)} au plus)`}
              </button>
              {asking && (
                <button type="button" onClick={onStop} className={BUTTON}>
                  Arrêter
                </button>
              )}
            </div>
          )}
          {(state.status === 'refused' || (options.status === 'ready' && models.length === 0)) &&
            others}
        </div>
      </div>
    </WorkflowFrame>
  )
}

/** The answer without a proposal (FR-10): its title takes the focus, above the need to complete. */
function Answer({ state, children }: { state: RequestState; children: ReactNode }) {
  if (state.status !== 'precisions' && state.status !== 'impossible') return null
  return (
    <section aria-labelledby="proposal-answer" className="space-y-4 rounded-lg border border-line p-4 split:p-5">
      <div>
        <h2
          id="proposal-answer"
          tabIndex={-1}
          data-answer=""
          className="text-xl leading-snug font-bold outline-none"
        >
          {state.status === 'precisions'
            ? 'Précisez votre besoin'
            : 'Ce besoin ne peut pas devenir un workflow'}
        </h2>
        <p className="mt-1 text-sm text-muted">{WRITTEN_BY_A_MODEL}</p>
      </div>
      {state.status === 'precisions' ? (
        <>
          <ul aria-label="Précisions à apporter" className="list-disc space-y-1 pl-5">
            {state.precisions.map((text, i) => (
              <li key={i} className="text-pretty wrap-anywhere">
                {text}
              </li>
            ))}
          </ul>
          <p className="text-pretty">Complétez votre texte ci-dessous, puis envoyez-le de nouveau.</p>
        </>
      ) : (
        <p className="text-pretty wrap-anywhere">{state.reason}</p>
      )}
      {children}
    </section>
  )
}

/** Said wherever such a text is shown (FR-6, FR-22). */
export const WRITTEN_BY_A_MODEL = "Écrit par un modèle d'IA, qui peut se tromper."

/** Without a proposal, two other ways to start (FR-12). */
function OtherStarts({ onExamples, onBlank }: Pick<Props, 'onExamples' | 'onBlank'>) {
  return (
    <div className="flex flex-wrap gap-2">
      <button type="button" onClick={onExamples} className={BUTTON}>
        Voir les exemples
      </button>
      <button type="button" onClick={onBlank} className={BUTTON}>
        Partir de zéro
      </button>
    </div>
  )
}

interface ModelChoiceProps {
  models: readonly ProposalModel[]
  chosen: ProposalModel | undefined
  error: string | null
  onChange: (modelId: string) => void
}

function ModelChoice({ models, chosen, error, onChange }: ModelChoiceProps) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block font-semibold">
        Modèle
      </label>
      <select
        id={id}
        value={chosen?.model.id ?? ''}
        aria-invalid={error !== null}
        aria-describedby={error === null ? `${id}-provider` : `${id}-provider ${id}-error`}
        data-failure={error === null ? undefined : ''}
        onChange={(e) => onChange(e.target.value)}
        className={FIELD}
      >
        {chosen === undefined && (
          <option value="" disabled>
            Choisissez un modèle
          </option>
        )}
        {models.map(({ model }) => (
          <option key={model.id} value={model.id}>
            {modelRefLabel(model)}
          </option>
        ))}
      </select>
      <p id={`${id}-provider`} className="mt-1.5 text-sm text-pretty text-muted">
        {chosen !== undefined && NEED_SENTENCES[chosen.model.provider]}
      </p>
      {error !== null && (
        <p id={`${id}-error`} role="alert" className="mt-1.5 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
