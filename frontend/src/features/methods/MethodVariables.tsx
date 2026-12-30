import { useId, useRef, useState } from 'react'
import { type MethodDraft, type ProposedVariable, proposeVariables } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { BUTTON } from '../agents/styles'
import { type Refusal, refusalOf } from '../chat/refusal'
import { TextField } from '../workflows/TextField'
import {
  type CandidateMistake,
  MAX,
  type MethodForm,
  type Mistake,
  withVariable,
  withoutVariable,
  written,
} from './methodForm'

interface Props {
  orgId: string
  form: MethodForm
  mistake: Mistake | null
  /** Of a method not saved yet: a model may propose the questions (FR-3). */
  source: { missionId: string; help: MethodDraft['help'] } | null
  canManageSpending: boolean
  onChange: (form: MethodForm) => void
}

type Candidate = ProposedVariable & { key: number }

const BLANK: ProposedVariable = { value: '', name: '', question: '' }

/**
 * What changes from one launch to the next (FR-3): a question takes the place of words, wherever
 * they are in the texts. A model may propose some, for a cost told before; nothing that it
 * proposes is kept until it is accepted.
 */
export function MethodVariables({
  orgId,
  form,
  mistake,
  source,
  canManageSpending,
  onChange,
}: Props) {
  const titleId = useId()
  const title = useRef<HTMLHeadingElement>(null)
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const nextKey = useRef(0)
  const [asking, setAsking] = useState(false)
  const [refused, setRefused] = useState<Refusal | null>(null)
  const [said, setSaid] = useState('')
  const { variables } = form
  const full = variables.length >= MAX.variables

  /** What is done takes its button away: the title of the part has the focus. */
  const say = (words: string) => {
    setSaid(words)
    title.current?.focus()
  }
  const show = (proposed: readonly ProposedVariable[]) =>
    setCandidates((shown) => [
      ...shown,
      ...proposed.map((one) => ({ ...one, key: nextKey.current++ })),
    ])
  const drop = (key: number) => setCandidates((shown) => shown.filter((one) => one.key !== key))

  const accept = (candidate: Candidate): CandidateMistake | null => {
    const next = withVariable(form, candidate)
    if ('at' in next) return next
    onChange(next)
    drop(candidate.key)
    say(`« ${candidate.value.trim()} » est remplacé par une question.`)
    return null
  }

  const ask = async (missionId: string) => {
    if (asking) return
    setAsking(true)
    setRefused(null)
    setSaid('')
    try {
      const proposed = await proposeVariables(orgId, missionId)
      show(proposed)
      setSaid(
        proposed.length === 0
          ? "Le modèle n'a rien trouvé qui change."
          : `${proposed.length} ${proposed.length > 1 ? 'questions proposées' : 'question proposée'}.`,
      )
    } catch (error) {
      setRefused(refusalOf(error, 'unknown'))
    } finally {
      setAsking(false)
    }
  }

  return (
    <section aria-labelledby={titleId} className="space-y-5">
      <h2
        id={titleId}
        ref={title}
        tabIndex={-1}
        className="text-xl leading-snug font-bold outline-none"
      >
        Ce qui change
      </h2>
      {variables.length > 0 && (
        <ul aria-label="Questions au lancement" className="space-y-4">
          {variables.map((variable, i) => (
            <li key={variable.name} className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <TextField
                  label={`Question pour ${written(variable.name)}`}
                  value={variable.question}
                  max={MAX.question}
                  error={mistake?.at === `variable-${i}` ? mistake.message : null}
                  onChange={(question) =>
                    onChange({
                      ...form,
                      variables: variables.with(i, { ...variable, question }),
                    })
                  }
                />
              </div>
              {/* The pages that a task reads are always asked for. */}
              {variable.kind === 'text' && (
                <button
                  type="button"
                  aria-label={`Retirer ${written(variable.name)}`}
                  onClick={() => {
                    onChange(withoutVariable(form, i))
                    say(`${written(variable.name)} est retiré des textes.`)
                  }}
                  className={BUTTON}
                >
                  Retirer
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {candidates.length > 0 && (
        <ul aria-label="Questions à ajouter" className="space-y-4">
          {candidates.map((candidate) => (
            <li key={candidate.key}>
              <CandidateForm
                candidate={candidate}
                full={full}
                onChange={(changed) =>
                  setCandidates((shown) =>
                    shown.map((one) => (one.key === candidate.key ? changed : one)),
                  )
                }
                onAccept={() => accept(candidate)}
                onDrop={() => {
                  drop(candidate.key)
                  say('')
                }}
              />
            </li>
          ))}
        </ul>
      )}
      {full ? (
        <p className="text-sm text-muted">{MAX.variables} questions au plus.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => show([BLANK])} className={BUTTON}>
            Ajouter une question
          </button>
          {source !== null && source.help !== null && (
            <button
              type="button"
              aria-disabled={asking}
              onClick={() => void ask(source.missionId)}
              className={`${BUTTON} aria-disabled:text-muted`}
            >
              Proposer des questions ({formatSpending(source.help.max_cost_usd)} au plus)
            </button>
          )}
        </div>
      )}
      <p role="status" className="text-sm text-muted empty:hidden">
        {asking ? 'Recherche de ce qui change…' : said}
      </p>
      {refused !== null && (
        <p role="alert" className="text-pretty text-danger">
          {messageFor(refused.code, {
            purpose: 'method',
            spending: refused.spending,
            canManageSpending,
          })}
        </p>
      )}
    </section>
  )
}

/** One to accept: written by the person, or by a model (plain text, that they may change). */
function CandidateForm({ candidate, full, onChange, onAccept, onDrop }: {
  candidate: Candidate
  full: boolean
  onChange: (candidate: Candidate) => void
  onAccept: () => CandidateMistake | null
  onDrop: () => void
}) {
  const [mistake, setMistake] = useState<CandidateMistake | null>(null)
  const errorAt = (at: CandidateMistake['at']) => (mistake?.at === at ? mistake.message : null)
  const edit = (patch: Partial<ProposedVariable>) => {
    onChange({ ...candidate, ...patch })
    setMistake(null)
  }
  return (
    <fieldset className="min-w-0 space-y-4 rounded-lg border border-line p-4">
      <legend className="sr-only">Question à ajouter</legend>
      <div className="grid gap-4 split:grid-cols-2">
        <TextField
          label="Mots à remplacer"
          value={candidate.value}
          max={MAX.sentence}
          // Written by hand, it was just asked for.
          autoFocus={candidate.value === '' && candidate.name === ''}
          error={errorAt('value')}
          onChange={(value) => edit({ value })}
        />
        <TextField
          label="Nom"
          value={candidate.name}
          max={MAX.variableName}
          error={errorAt('name')}
          onChange={(name) => edit({ name })}
        />
      </div>
      <TextField
        label="Question"
        value={candidate.question}
        max={MAX.question}
        error={errorAt('question')}
        onChange={(question) => edit({ question })}
      />
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          aria-disabled={full}
          onClick={() => !full && setMistake(onAccept())}
          className={`${BUTTON} aria-disabled:text-muted`}
        >
          Remplacer dans les textes
        </button>
        <button type="button" onClick={onDrop} className={BUTTON}>
          Ignorer
        </button>
      </div>
    </fieldset>
  )
}
