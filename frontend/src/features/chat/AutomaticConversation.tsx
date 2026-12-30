import { type ReactNode, useContext, useEffect, useRef, useState } from 'react'
import { type ChoiceView, type Wanted, chooseMode } from '../../lib/api'
import { MODE_LABELS, choiceSentence } from '../../lib/choice'
import { useKnowledgeBases } from '../knowledge-bases/useKnowledgeBases'
import { ChatDraftContext } from './chatDraft'
import { ChoiceLine } from './ChoiceLine'
import { ConversationFrame, RequestTitle } from './ConversationFrame'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { ModeAndModel } from './ModeAndModel'
import type { Opening } from './opening'
import { type Refusal, refusalOf, useRefusalMessage } from './refusal'
import { RAG_AGENT } from './useChat'
import { useFollowEnd } from './useFollowEnd'

/** Its key in the list of the agents: the server knows none of this name. */
export const AUTOMATIC_AGENT = 'automatic'

const AUTOMATIC: Wanted = { mode: null, modelId: null }
const LOST = 'network_error'
/** The exchanges are in the conversation that opens. */
const NO_EXCHANGE: readonly unknown[] = []

type Stage =
  /** `missing`: the last request needs bases, and none is chosen. */
  | { status: 'writing'; missing: ChoiceView | null; refusal: Refusal | null }
  | { status: 'choosing'; request: string }
  /** `id`: another one for each conversation opened. */
  | { status: 'open'; id: number; request: string; choice: ChoiceView }

interface Props {
  orgId: string
  /** The agents of Forge offered to this person. */
  agents: readonly string[]
  /** The conversation of the agent that was chosen. */
  conversation: (agent: string, opening: Opening) => ReactNode
}

/**
 * « Automatique » (spec 038): the person writes, Forge says how it will answer in one line, and
 * the conversation of that mode opens with the request. Nothing is sent when bases are missing: the
 * text goes back to the field, and their choice opens. « Changer » asks again, elsewhere: the
 * conversation left stays in the history.
 */
export function AutomaticConversation({ orgId, agents, conversation }: Props) {
  const [stage, setStage] = useState<Stage>({ status: 'writing', missing: null, refusal: null })
  const [bases, setBases] = useState<readonly string[]>([])
  const [wanted, setWanted] = useState(AUTOMATIC)
  const readsBases = agents.includes(RAG_AGENT)
  const mine = useKnowledgeBases(orgId, readsBases)
  const memory = useContext(ChatDraftContext)?.memory
  const refusalMessage = useRefusalMessage()
  const running = useRef<AbortController | null>(null)
  const lastId = useRef(0)
  const follow = useFollowEnd(NO_EXCHANGE, null)
  useEffect(() => () => running.current?.abort(), [])

  const names =
    mine.state.status === 'ready'
      ? mine.state.bases.filter((base) => bases.includes(base.id)).map((base) => base.name)
      : []

  /** False: the text goes back to the field. */
  const open = async (request: string, asked: Wanted): Promise<boolean> => {
    const abort = new AbortController()
    running.current = abort
    setStage({ status: 'choosing', request })
    try {
      const choice = await chooseMode(orgId, request, bases, asked, abort.signal)
      if (abort.signal.aborted) return false
      if (choice.needs_bases) {
        setStage({ status: 'writing', missing: choice, refusal: null })
        return false
      }
      setStage({ status: 'open', id: ++lastId.current, request, choice })
      return true
    } catch (error) {
      if (!abort.signal.aborted) {
        setStage({ status: 'writing', missing: null, refusal: refusalOf(error, LOST) })
      }
      return false
    }
  }

  const redo = (request: string, asked: Wanted) => {
    // The field that is about to appear holds it, should the choice be refused.
    memory?.keepText(request)
    memory?.arriveAt('field')
    setWanted(asked)
    void open(request, asked)
  }

  const start = () => {
    setStage({ status: 'writing', missing: null, refusal: null })
    setBases([])
    setWanted(AUTOMATIC)
    void mine.reload()
  }

  const isBusy = stage.status === 'choosing'
  return (
    <>
      <p role="status" className="sr-only">
        {toldOf(stage)}
      </p>
      {stage.status === 'open' ? (
        <div key={stage.id} className="contents">
          {conversation(stage.choice.agent, {
            request: stage.request,
            start: {
              modelId: stage.choice.model.id,
              automatic: stage.choice.model_by === 'automatic',
              ...(stage.choice.mode === 'direct' ? {} : { knowledgeBaseIds: bases }),
            },
            line: (
              <ChoiceLine
                orgId={orgId}
                agents={agents}
                choice={stage.choice}
                bases={{ ids: bases, names }}
                onRedo={(asked) => redo(stage.request, asked)}
              />
            ),
            onNew: start,
          })}
        </div>
      ) : (
        <ConversationFrame
          title="Que voulez-vous faire ?"
          add={
            readsBases && (
              <KnowledgeBasePicker
                state={mine.state}
                selected={bases}
                onChange={setBases}
                disabled={isBusy}
                optional
                takesFiles={false}
              />
            )
          }
          needsChoice={stage.status === 'writing' && stage.missing !== null}
          chosen={names.length === 0 ? [] : [`Bases : ${names.join(', ')}`]}
          modelChoice={
            <ModeAndModel
              orgId={orgId}
              agents={agents}
              bases={bases}
              wanted={wanted}
              onChange={setWanted}
              disabled={isBusy}
            />
          }
          canSend
          onSend={(text) => open(text, wanted)}
          onStop={() => {
            running.current?.abort()
            setStage({ status: 'writing', missing: null, refusal: null })
          }}
          onNew={() => {
            running.current?.abort()
            start()
          }}
          isEmpty={!isBusy}
          isBusy={isBusy}
          model={null}
          follow={follow}
        >
          {stage.status === 'choosing' && (
            <>
              <RequestTitle text={stage.request} />
              <p className="text-muted">Choix du mode…</p>
            </>
          )}
          {stage.status === 'writing' && stage.missing !== null && (
            <p className="mt-4 text-center text-pretty text-warn">{basesNeeded(stage.missing)}</p>
          )}
          {stage.status === 'writing' && stage.refusal !== null && (
            <p role="alert" className="mt-4 text-center text-pretty text-danger">
              {refusalMessage(stage.refusal)}
            </p>
          )}
        </ConversationFrame>
      )}
    </>
  )
}

function basesNeeded({ mode }: ChoiceView): string {
  return `${MODE_LABELS[mode]} : choisissez les bases à lire, puis envoyez.`
}

function toldOf(stage: Stage): string {
  switch (stage.status) {
    case 'choosing':
      return 'Forge choisit comment répondre.'
    case 'open':
      return choiceSentence(stage.choice)
    case 'writing':
      return stage.missing === null ? '' : basesNeeded(stage.missing)
  }
}
