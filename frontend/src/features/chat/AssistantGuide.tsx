import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { exampleSales } from '../../lib/exampleSales'
import { ACCEPT_ATTRIBUTE } from '../../lib/knowledgeBases'
import { ConfirmBox } from '../agents/ConfirmBox'
import { BUTTON, MAIN_BUTTON, QUIET_BUTTON } from '../agents/styles'
import { AssistantCard } from './AssistantCard'
import { nameOf } from './makeAssistant'
import { useRefusalMessage } from './refusal'
import { TryAgain } from './TryAgain'
import type { AssistantGuideOf } from './useAssistantGuide'
import { useArrival } from './useArrival'

/** The files of the discussion, as far as the guide needs them. */
export interface GuideFiles {
  /** At least one is attached and read. */
  hasAny: boolean
  /** `attachments:add`. */
  canAdd: boolean
  choose: (files: File[]) => void
  /** Not theirs: its level needs no choice. */
  chooseExample: (file: File) => void
}

interface Props {
  orgId: string
  guide: AssistantGuideOf
  files: GuideFiles
  conversationId: string | null
  /** An answer is on its way elsewhere in the discussion. */
  isBusy: boolean
  /** The card was tried: what matters now is what to do next. */
  wasTried: boolean
  /** « Autre chose »: the person writes it. */
  onWrite: () => void
  onTry: (question: string) => void
  onMade: (agentId: string) => void
}

/** Its models are those that fill in a form, as the guide does. */
const GUIDED = { kind: 'builtin', name: 'assistant' } as const
const OTHER = 'Autre chose'
const UNKNOWN = 'Je ne sais pas'
const ATTACHED = "J'ai joint mon fichier."

/**
 * Making an assistant, one question at a time (spec 049): the message field answers too. The
 * questions and the card are written by a model: React text only.
 */
export function AssistantGuide(props: Props) {
  const { guide, files, isBusy } = props
  const refusalMessage = useRefusalMessage()
  const current = guide.guide
  const busy = guide.isBusy || isBusy
  const section = useRef<HTMLElement>(null)
  // The button that gave the file is gone: the keyboard goes on from the next thing to do.
  useEffect(() => {
    if (files.hasAny && document.activeElement === document.body) {
      section.current?.querySelector('button')?.focus()
    }
  }, [files.hasAny])

  if (guide.waiting !== null && current !== null) {
    const { waiting } = guide
    return (
      <ConfirmBox
        title={`Vous n'avez pas terminé « ${nameOf(current)} ».`}
        confirmLabel="En créer un autre"
        cancelLabel="Le reprendre"
        busy={guide.isBusy}
        onConfirm={() => void guide.start({ ...waiting, replace: true })}
        onCancel={guide.resume}
      />
    )
  }

  const refused = guide.refusal !== null && (
    <div>
      <p role="alert" className="text-pretty text-danger">
        {refusalMessage(guide.refusal)}
      </p>
      {current?.draft == null && (
        <TryAgain
          code={guide.refusal.code}
          onAgain={() => guide.again()}
          others={{
            orgId: props.orgId,
            target: GUIDED,
            failed: null,
            onChoose: guide.again,
          }}
        />
      )}
    </div>
  )
  if (current === null) {
    return (
      <div className="mb-6 space-y-3">
        {guide.isBusy ? <Preparing /> : refused}
        {!guide.isBusy && (
          <button type="button" onClick={guide.close} className={QUIET_BUTTON}>
            Annuler
          </button>
        )}
      </div>
    )
  }

  const answered = current.turns.filter((turn) => turn.answer !== null)
  const question = current.draft === null ? (current.turns.at(-1)?.question ?? null) : null
  return (
    <section ref={section} aria-label="Création de votre assistant" className="mb-6 space-y-5">
      {/* Under the card, they would push what matters off a phone; « Revenir » shows them again. */}
      {current.draft === null && answered.length > 0 && (
        <ol aria-label="Vos réponses" className="space-y-3">
          {answered.map((turn, i) => (
            <li key={i} className="wrap-anywhere">
              {turn.question !== null && <p className="text-muted">{turn.question.text}</p>}
              <p className="font-semibold whitespace-pre-wrap">{turn.answer}</p>
            </li>
          ))}
        </ol>
      )}
      {guide.isBusy && question !== null ? (
        <Preparing />
      ) : question !== null ? (
        // A new question takes the focus of the button that was pressed.
        <Question key={current.revision} text={question.text}>
          {question.gives !== 'nothing' && (
            <Giving
              first={question.gives}
              files={files}
              busy={busy}
              onContinue={() => void guide.answer(ATTACHED, props.conversationId)}
            />
          )}
          <Choices
            choices={question.choices}
            busy={busy}
            onChoose={(choice) => {
              if (choice === OTHER) props.onWrite()
              else void guide.answer(choice, props.conversationId)
            }}
            offersUnknown={!question.choices.includes(OTHER)}
          />
        </Question>
      ) : (
        current.draft !== null && (
          <AssistantCard
            key={current.id}
            orgId={props.orgId}
            draft={current.draft}
            busy={busy}
            compact={props.wasTried}
            files={
              current.draft.source === 'file' && !files.hasAny ? (
                <Giving first="file" files={files} busy={busy} />
              ) : null
            }
            onSave={guide.save}
            onTry={props.onTry}
            onMake={async () => {
              const id = await guide.make()
              if (id !== null) props.onMade(id)
            }}
          />
        )
      )}
      {refused}
      <div className="flex flex-wrap gap-2">
        {current.can_go_back && (
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => {
              if (!busy) void guide.back()
            }}
            className={QUIET_BUTTON}
          >
            Revenir
          </button>
        )}
        {(current.draft !== null || current.turns.length > 1) && (
          <button type="button" onClick={guide.close} className={QUIET_BUTTON}>
            Finir plus tard
          </button>
        )}
        <button
          type="button"
          aria-disabled={busy}
          onClick={() => {
            if (!busy) void guide.cancel()
          }}
          className={QUIET_BUTTON}
        >
          Annuler
        </button>
      </div>
    </section>
  )
}

function Preparing() {
  return (
    <p role="status" className="text-muted">
      Un instant…
    </p>
  )
}

function Question({ text, children }: { text: string; children: ReactNode }) {
  const heading = useArrival<HTMLHeadingElement>()
  return (
    <div className="space-y-3">
      <h2
        ref={heading}
        tabIndex={-1}
        className="scroll-my-6 text-[1.3125rem] leading-snug font-bold text-pretty wrap-anywhere outline-none"
      >
        {text}
      </h2>
      {children}
    </div>
  )
}

function Choices({
  choices,
  busy,
  offersUnknown,
  onChoose,
}: {
  choices: readonly string[]
  busy: boolean
  offersUnknown: boolean
  onChoose: (choice: string) => void
}) {
  const all = offersUnknown ? [...choices, UNKNOWN] : choices
  return (
    <ul className="flex flex-wrap gap-2">
      {all.map((choice) => (
        <li key={choice} className="max-w-full">
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => {
              if (!busy) onChoose(choice)
            }}
            className={`${BUTTON} max-w-full text-left whitespace-normal wrap-anywhere`}
          >
            {choice}
          </button>
        </li>
      ))}
    </ul>
  )
}

/** Opens the right selector at once (FR-3); nothing leaves before the person chose its level. */
function Giving({
  first,
  files,
  busy,
  onContinue,
}: {
  first: 'file' | 'photo'
  files: GuideFiles
  busy: boolean
  onContinue?: () => void
}) {
  if (!files.canAdd) return null
  const photo = (
    <Picker key="photo" label="Prendre une photo" accept="image/jpeg,image/png" isPhoto files={files} />
  )
  const file = <Picker key="file" label="Joindre un fichier" accept={ACCEPT_ATTRIBUTE} files={files} />
  return (
    <div className="flex flex-wrap gap-2">
      {files.hasAny && onContinue !== undefined && (
        <button
          type="button"
          aria-disabled={busy}
          onClick={() => {
            if (!busy) onContinue()
          }}
          className={MAIN_BUTTON}
        >
          Continuer
        </button>
      )}
      {first === 'photo' ? [photo, file] : [file, photo]}
      {!files.hasAny && (
        <button type="button" onClick={() => files.chooseExample(exampleSales())} className={BUTTON}>
          Prendre un exemple
        </button>
      )}
    </div>
  )
}

function Picker({
  label,
  accept,
  isPhoto = false,
  files,
}: {
  label: string
  accept: string
  isPhoto?: boolean
  files: GuideFiles
}) {
  return (
    <label
      className={`${BUTTON} relative has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink`}
    >
      {label}
      <input
        type="file"
        accept={accept}
        capture={isPhoto ? 'environment' : undefined}
        className="sr-only"
        onChange={(e) => {
          const input = e.currentTarget
          if (input.files !== null) files.choose(Array.from(input.files))
          input.value = ''
        }}
      />
    </label>
  )
}
