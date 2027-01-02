import { type ReactNode, useContext, useEffect, useMemo, useRef, useState } from 'react'
import {
  ANALYST_AGENT,
  type ActionCandidate,
  type ChoiceView,
  type ConversationView,
  type ForgeAction,
  MISSION_AGENT,
  type NamedBase,
  type OpenedAction,
  type Wanted,
  chooseMode,
  openAction,
  prefillAnswers,
} from '../../lib/api'
import { MODE_AGENTS, MODE_LABELS, choiceSentence } from '../../lib/choice'
import { MESSAGE_MODE_LABELS } from '../../lib/forge'
import { type Destination, useForgeNavigation } from '../../lib/forgeNavigation'
import { ConfirmBox } from '../agents/ConfirmBox'
import { BUTTON, SMALL_BUTTON } from '../agents/styles'
import { ChartAsked } from '../answer/answerBlocks'
import { asksForChart } from '../answer/asksForChart'
import { ActionCard } from './ActionCard'
import { AnalysisExchange } from './AnalystConversation'
import { AssistantGuide } from './AssistantGuide'
import { AttachFile, Attachments } from './Attachments'
import { NoSharedAgent } from './ChatFrame'
import { ConversationChangedContext, DraftMemoryContext } from './chatDraft'
import { ChoiceLine } from './ChoiceLine'
import { ConversationFrame, RequestTitle } from './ConversationFrame'
import { Message } from './ConversationLayout'
import { MakeAssistantContext, nameOf } from './makeAssistant'
import { HomeChoices } from './HomeChoices'
import { KnowledgeBasePicker } from './KnowledgeBasePicker'
import { MissionExchange } from './MissionConversation'
import { ModeAndModel } from './ModeAndModel'
import { NamedApplication } from './NamedApplication'
import { type Refusal, refusalOf, useRefusalMessage } from './refusal'
import { TryAgain } from './TryAgain'
import { useAnalysis } from './useAnalysis'
import { useAnnouncement } from './useAnnouncement'
import { useAssistantGuide } from './useAssistantGuide'
import { useAttachments } from './useAttachments'
import { type ChatMessage, RAG_AGENT, mayHaveActed, useChat } from './useChat'
import { OpenedAnswerContext } from './useCitationViewer'
import { useDiscussion } from './useDiscussion'
import { useFollowEnd } from './useFollowEnd'
import { useForgeBases } from './useForgeBases'
import { type MissionStart, useMission } from './useMission'
import { usePickers } from './usePickers'

/** Its hyphen does not break: « voulez- » is never left alone at the end of a line. */
export const HOME_TITLE = "Bonjour, que voulez\u2011vous faire aujourd'hui ?"

const AUTOMATIC: Wanted = { mode: null, modelId: null }
const ASSISTANT = { kind: 'builtin', name: 'assistant' } as const
const DOCUMENTS = { kind: 'builtin', name: RAG_AGENT } as const
const LOST = 'network_error'

/** How an exchange was treated, above its answer. */
type Treated =
  | { by: 'mode'; choice: ChoiceView; bases: readonly string[]; names: readonly string[] }
  | { by: 'agent'; name: string }
  /** The assistant being made (spec 049). */
  | { by: 'trial'; name: string }

/** What may be opened instead of an answer, until the person says so. */
interface Proposal {
  id: number
  request: string
  asTable: boolean
  choice: ChoiceView
  action: ForgeAction
  refusal: Refusal | null
}

type Question = Extract<ChatMessage, { kind: 'user' }>
type Entry =
  | { kind: 'chat'; id: number; question: Question; answer: ChatMessage | undefined }
  | { kind: 'analysis'; id: number; turn: ReturnType<typeof useAnalysis>['turns'][number] }
  | { kind: 'mission'; id: number; turn: ReturnType<typeof useMission>['turns'][number] }
  | { kind: 'proposal'; id: number; proposal: Proposal }
  | { kind: 'choosing'; id: number; request: string }

interface Props {
  orgId: string
  /** The agents of Forge offered to this person. */
  agents: readonly string[]
  /** `attachments:add`. */
  canAttach: boolean
  /** `configured_agents:create`. */
  canMakeAgent?: boolean
  /** Opened again from the history, with its exchanges; `waiting`: its Mission that waits or works. */
  initial?: { view: ConversationView; waiting: MissionStart['waiting'] }
  past?: ReactNode
  onNewConversation?: () => void
}

/**
 * One discussion with « Forge » (spec 040; ADR-0031): each message is answered in its own mode, chosen
 * by Forge (spec 038) or by the person, and all follow each other in one thread that the server
 * knows. The bases may change at any time. When a message asks for something that is done
 * elsewhere, a card says where; nothing is launched here.
 */
export function ForgeConversation({
  orgId,
  agents,
  canAttach,
  canMakeAgent = false,
  initial,
  past,
  onNewConversation,
}: Props) {
  const view = initial?.view
  const readsBases = agents.includes(RAG_AGENT)
  const bases = useForgeBases(orgId, readsBases, view)
  const discussion = useDiscussion(view?.id)

  // The bases of the message on its way: those of the discussion once the server accepts it.
  const sent = useRef<{ ids: readonly string[]; confidential: boolean } | null>(null)
  const { keep } = bases
  const thread = useMemo(
    () => ({
      ...discussion,
      begin: (id: string) => {
        discussion.begin(id)
        if (sent.current !== null) keep(sent.current.ids, sent.current.confidential)
        sent.current = null
      },
    }),
    [discussion, keep],
  )
  const chat = useChat(orgId, ASSISTANT, view, thread)
  const analysis = useAnalysis(orgId, view, thread)
  const mission = useMission(
    orgId,
    initial && { ...initial.view, waiting: initial.waiting },
    thread,
  )
  const files = useAttachments(orgId, discussion.id, chat.begin, view !== undefined)

  const pickers = usePickers(files, canAttach && readsBases)

  // From « Applications » (spec 051): the files chosen there, or the data to choose.
  const memory = useContext(DraftMemoryContext)
  const { choose: chooseFiles, pick } = files
  useEffect(() => {
    const given = memory?.takeFiles() ?? []
    if (given.length > 0) chooseFiles(given)
    const picking = memory?.takePicking() ?? null
    if (picking !== null) pick(picking)
  }, [memory, chooseFiles, pick])

  const [treated, setTreated] = useState<Readonly<Record<number, Treated>>>({})
  const [proposals, setProposals] = useState<readonly Proposal[]>([])
  const [choosing, setChoosing] = useState<{ id: number; request: string } | null>(null)
  const [opening, setOpening] = useState(false)
  const [wanted, setWanted] = useState(AUTOMATIC)
  const [missing, setMissing] = useState<ChoiceView | null>(null)
  const [refused, setRefused] = useState<Refusal | null>(null)
  const [givenBack, setGivenBack] = useState<{ text: string } | null>(null)
  /** Who has the last message: its refusal is the one shown. */
  const [last, setLast] = useState<'chat' | 'analysis' | 'mission' | null>(null)
  const [said, setSaid] = useState('')
  const abort = useRef<AbortController | null>(null)
  useEffect(() => () => abort.current?.abort(), [])

  // Making an assistant (spec 049): `tried` holds the id of the guide whose card was tried.
  const guide = useAssistantGuide(orgId, canMakeAgent && agents.includes(RAG_AGENT))
  // From « Mission » (spec 060): the assistant asked for there.
  const startGuide = useRef(guide.start)
  useEffect(() => {
    startGuide.current = guide.start
  })
  const isGuideRead = guide.isRead
  useEffect(() => {
    if (!isGuideRead) return
    const asked = memory?.takeMaking() ?? null
    if (asked !== null) void startGuide.current(asked)
  }, [memory, isGuideRead])
  const [tried, setTried] = useState<string | null>(null)
  const [writing, setWriting] = useState(0)

  const navigation = useForgeNavigation()
  const onChanged = useContext(ConversationChangedContext)
  const refusalMessage = useRefusalMessage()

  const entries = useMemo(() => {
    const all: Entry[] = [
      ...exchangesOf(chat.messages),
      ...analysis.turns.map((turn): Entry => ({ kind: 'analysis', id: turn.id, turn })),
      ...mission.turns.map((turn): Entry => ({ kind: 'mission', id: turn.id, turn })),
      ...proposals.map((proposal): Entry => ({ kind: 'proposal', id: proposal.id, proposal })),
    ]
    all.sort((a, b) => a.id - b.id)
    if (choosing !== null) all.push({ kind: 'choosing', ...choosing })
    return all
  }, [chat.messages, analysis.turns, mission.turns, proposals, choosing])

  const refusal =
    refused ??
    (last === 'chat'
      ? chat.error
      : last === 'analysis'
        ? analysis.refusal
        : last === 'mission'
          ? mission.refusal
          : null)
  const follow = useFollowEnd(entries, refusal)
  const announcement = useAnnouncement(chat.messages.at(-1), chat.isStreaming)
  const [answerId, setAnswerId] = useState<string | null>(null)
  const openedAnswer = useMemo(() => ({ answerId, setAnswerId }), [answerId])

  if (chat.forbidden || analysis.forbidden || mission.forbidden) return <NoSharedAgent />

  const isAnswering = chat.isStreaming || analysis.isBusy || mission.isBusy
  const isBusy = choosing !== null || opening || isAnswering || guide.isBusy
  const canMake = canMakeAgent && readsBases
  const making = guide.isOpen && guide.waiting === null ? guide.guide : null
  const hasFiles = files.list?.attachments.some((one) => one.status === 'indexed') ?? false
  /** Its question comes next: the first gestures would only push the field away (spec 051). */
  const hasAttached = (files.list?.attachments.length ?? 0) > 0
  const isHome = entries.length === 0 && past === undefined && !guide.isOpen
  const over = refusal?.code === 'conversation_not_found' || refusal?.code === 'conversation_deleted'
  const readsConfidential =
    bases.confidential || files.list?.attachments.some((one) => one.level === 'confidential')

  const treat = (one: Treated) => {
    const id = discussion.comingNumber() // read now: the update may run after the message is numbered
    setTreated((before) => ({ ...before, [id]: one }))
  }
  const noted = (ids: readonly string[]) => {
    sent.current = { ids, confidential: bases.hasConfidential(ids) }
    return bases.toSend(ids) ?? undefined
  }

  /** Answers in the mode of `choice`; false: nothing was asked, or a limit refused it. */
  const answer = (
    request: string,
    choice: ChoiceView,
    ids: readonly string[],
    names: readonly string[],
    asTable: boolean,
  ): Promise<boolean> => {
    treat({ by: 'mode', choice, bases: ids, names })
    setSaid(choiceSentence(choice))
    setWanted(AUTOMATIC)
    const start = {
      modelId: choice.model.id,
      automatic: choice.model_by === 'automatic',
      knowledgeBaseIds: noted(ids),
    }
    switch (choice.agent) {
      case ANALYST_AGENT:
        setLast('analysis')
        return analysis.send(request, start)
      case MISSION_AGENT:
        setLast('mission')
        return mission.send(request, start)
      case RAG_AGENT:
        setLast('chat')
        return chat.send(request, { ...start, target: DOCUMENTS, asTable })
      default:
        setLast('chat')
        return chat.send(request, { ...start, target: ASSISTANT })
    }
  }

  const ask = (request: string, agent: ActionCandidate, asTable: boolean): Promise<boolean> => {
    treat({ by: 'agent', name: agent.name })
    setSaid(`Assistant ${agent.name}`)
    setLast('chat')
    sent.current = null // it has its own bases
    return chat.send(request, { target: { kind: 'configured', id: agent.id }, asTable })
  }

  /**
   * Chooses how to treat a message, then does it, or shows what may be opened instead. False: the
   * text goes back to the field. `added`: a base that the person has just added to the others.
   */
  const go = async (
    request: string,
    asked: Wanted,
    asTable = false,
    added: NamedBase | null = null,
  ): Promise<boolean> => {
    const ids = added === null ? bases.ids : [...bases.ids, added.id]
    const names = added === null ? bases.names : [...bases.names, added.name]
    const run = new AbortController()
    abort.current = run
    setRefused(null)
    setMissing(null)
    setLast(null)
    setSaid('Forge choisit comment répondre.')
    setChoosing({ id: Number.MAX_SAFE_INTEGER, request })
    let choice: ChoiceView
    try {
      const place = { threadId: discussion.id, bases: bases.toSend(ids) }
      choice = await chooseMode(orgId, request, place, asked, run.signal)
    } catch (error) {
      if (!run.signal.aborted) {
        setRefused(refusalOf(error, LOST))
        setChoosing(null)
        setSaid('')
      }
      return false
    }
    if (run.signal.aborted) return false
    setChoosing(null)
    const action = choice.action ?? null
    if (action?.kind === 'make_agent' && action.allowed && canMake) {
      setSaid('')
      setTried(null)
      return guide.start({ request, ...placeOf(discussion.id) })
    }
    if (action !== null) {
      const [only] = action.candidates
      // Accepted once, it is asked again without a word (plan P5).
      if (action.kind === 'ask_agent' && action.candidates.length === 1 && only.accepted) {
        return ask(request, only, asTable)
      }
      setSaid('')
      const proposal = { id: discussion.nextNumber(), request, asTable, choice, action }
      setProposals((before) => [...before, { ...proposal, refusal: null }])
      return true
    }
    if (choice.needs_bases) {
      setMissing(choice)
      setSaid(basesNeeded(choice, canAttach))
      return false
    }
    if (await answer(request, choice, ids, names, asTable)) return true
    setWanted(asked)
    return false
  }

  /** A question to the card on the screen, on its own bases and the files of the discussion. */
  const tryCard = async (question: string): Promise<boolean> => {
    if (making === null || making.draft === null) return false
    setRefused(null)
    treat({ by: 'trial', name: making.draft.name })
    setSaid(`Essai de ${making.draft.name}`)
    setLast('chat')
    sent.current = null
    setTried(making.id)
    return chat.send(question, { target: DOCUMENTS, guideRevision: making.revision })
  }

  /** While an assistant is being made, the field answers its question, or tries its card. */
  const onSend = (text: string, asTable: boolean): Promise<boolean> => {
    if (making === null) return go(text, wanted, asTable)
    return making.draft === null ? guide.answer(text, discussion.id) : tryCard(text)
  }

  /** From a button: the field takes the request if it was not sent. */
  const again = async (request: string, asked: Wanted, more?: { asTable?: boolean; base?: NamedBase }) => {
    if (await go(request, asked, more?.asTable, more?.base)) return
    setWanted(asked)
    setGivenBack({ text: request })
  }

  /** Under the last exchange, when it failed (spec 058, FR-4). */
  const tryAgain = (id: number, request: string, code: string, drop: () => void, same?: () => Promise<boolean>) => {
    const one = treated[id]
    if (isBusy || over || one === undefined) return null
    const withModel = (modelId: string | null) => {
      if (one.by !== 'mode') return
      drop()
      void again(request, { mode: one.choice.mode, modelId })
    }
    const { choice } = one.by === 'mode' ? one : { choice: null }
    return (
      <TryAgain
        code={code}
        onAgain={() => {
          if (same === undefined) {
            withModel(choice?.model_by === 'person' ? choice.model.id : null)
            return
          }
          treat(one)
          if (one.by === 'mode') noted(one.bases)
          void same().then((sent) => sent || setGivenBack({ text: request }))
        }}
        others={
          choice && {
            orgId,
            target: { kind: 'builtin', name: MODE_AGENTS[choice.mode] },
            knowledgeBaseIds: choice.mode === 'direct' ? undefined : bases.ids,
            failed: choice.model.id,
            onChoose: withModel,
          }
        }
      />
    )
  }
  const lastChat = chat.messages.findLast((message) => message.kind === 'user')

  const without = (id: number) => setProposals((all) => all.filter((one) => one.id !== id))

  const open = async (
    { id, request, action, asTable }: Proposal,
    candidate: ActionCandidate | null,
    kind = action.kind,
  ) => {
    if (kind === 'ask_agent') {
      if (candidate === null) return
      without(id)
      if (!(await ask(request, candidate, asTable))) setGivenBack({ text: request })
      return
    }
    if (navigation === null) return
    setOpening(true)
    try {
      const place = { threadId: discussion.id, bases: bases.toSend(bases.ids) }
      noted(bases.ids)
      const threadId = await openAction(orgId, opened(request, kind, action, candidate), place)
      thread.begin(threadId)
      onChanged()
      const answers =
        kind === 'launch' && candidate !== null
          ? // Without them, the person fills them in, as always.
            await prefillAnswers(orgId, candidate.id, request, threadId).catch(() => [])
          : []
      without(id)
      const destination = destinationOf(request, kind, action, candidate, answers)
      if (destination !== null) navigation.open(destination)
    } catch (error) {
      const why = refusalOf(error, LOST)
      setProposals((all) => all.map((one) => (one.id === id ? { ...one, refusal: why } : one)))
    } finally {
      setOpening(false)
    }
  }

  const startAgain = () => {
    if (onNewConversation !== undefined) {
      onNewConversation()
      return
    }
    abort.current?.abort()
    chat.reset()
    analysis.reset()
    mission.reset()
    files.reset()
    bases.reset()
    guide.close()
    setTried(null)
    setTreated({})
    setProposals([])
    setChoosing(null)
    setWanted(AUTOMATIC)
    setMissing(null)
    setRefused(null)
    setLast(null)
    setSaid('')
  }

  const makeOne =
    canMake && !isBusy && making === null
      ? (messageId: string) => {
          setTried(null)
          void guide.start({ message_id: messageId, ...placeOf(discussion.id) })
        }
      : null

  const lineOf = (id: number, request: string): ReactNode => {
    const one = treated[id]
    if (one === undefined) return null
    return (
      <div className="mb-3 text-sm text-muted">
        {one.by === 'trial' ? (
          <p className="wrap-anywhere">Essai : {one.name}</p>
        ) : one.by === 'agent' ? (
          <p className="wrap-anywhere">
            {MESSAGE_MODE_LABELS.agent} : {one.name}
          </p>
        ) : (
          <ChoiceLine
            orgId={orgId}
            agents={agents}
            choice={one.choice}
            bases={{ ids: one.bases, names: one.names }}
            busy={isBusy}
            onRedo={(asked) => void again(request, asked)}
          />
        )}
      </div>
    )
  }

  return (
    <>
      <p role="status" className="sr-only">
        {said}
      </p>
      <ConversationFrame
        title={HOME_TITLE}
        perMessage
        add={
          readsBases && (
            <div className="space-y-4">
              <KnowledgeBasePicker
                state={bases.state}
                selected={bases.ids}
                onChange={bases.change}
                disabled={isBusy}
                optional
                takesFiles={false}
              />
              {bases.asking !== null && (
                <ConfirmBox
                  title={`Ajouter « ${bases.asking.name} » ?`}
                  confirmLabel="Ajouter cette base"
                  cancelLabel="Annuler"
                  onConfirm={bases.confirm}
                  onCancel={bases.cancel}
                >
                  Base confidentielle : cette discussion le devient aussi, et le reste même si vous
                  retirez la base.
                </ConfirmBox>
              )}
              <ModeAndModel
                orgId={orgId}
                agents={agents}
                bases={bases.ids}
                wanted={wanted}
                onChange={setWanted}
                disabled={isBusy}
              />
            </div>
          )
        }
        attach={canAttach && readsBases && !over && <AttachFile onChoose={files.choose} />}
        attachments={
          readsBases && (
            <Attachments
              files={files}
              canAdd={canAttach && !over}
              hasStarted={discussion.id !== null}
              start={{ kind: 'rag', knowledgeBaseIds: [...bases.ids], forge: true }}
              isBusy={isBusy || !bases.ready}
              isAnswering={isBusy}
              onNew={startAgain}
              onTaken={() => setWriting((n) => n + 1)}
            />
          )
        }
        onDropFiles={canAttach && readsBases && !over ? files.choose : undefined}
        needsChoice={missing !== null && !hasFiles}
        chosen={[
          // The assistant being made has its own sources, told on its card.
          ...(bases.names.length === 0 || making !== null ? [] : [`Bases : ${bases.names.join(', ')}`]),
          ...(wanted.mode === null ? [] : [`Mode : ${MODE_LABELS[wanted.mode]}`]),
          ...(readsConfidential ? ['Discussion confidentielle'] : []),
        ]}
        offersTable={readsBases && making === null}
        pickers={over ? undefined : pickers}
        placeholder={
          making === null
            ? isHome
              ? 'Par exemple, je veux suivre mes ventes'
              : undefined
            : making.draft === null ? 'Votre réponse…' : 'Essayez une question…'
        }
        focusAsked={writing}
        above={making === null && ((text) => <NamedApplication orgId={orgId} text={text} />)}
        givenBack={givenBack}
        canSend={bases.ready && !over && !files.hasWaiting}
        onSend={(text, { asTable }) => onSend(text, asTable)}
        onStop={
          choosing !== null
            ? () => {
                abort.current?.abort()
                setChoosing(null)
                setSaid('')
              }
            : chat.isStreaming
              ? chat.stop
              : undefined
        }
        onNew={startAgain}
        isEmpty={isHome}
        isBusy={isBusy}
        announcement={announcement}
        model={chat.model ?? analysis.model ?? mission.model}
        follow={follow}
      >
        <MakeAssistantContext value={makeOne}>
        <OpenedAnswerContext value={openedAnswer}>
          {past}
          {entries.map((entry) => {
            switch (entry.kind) {
              case 'choosing':
                return (
                  <div key="choosing" className="mb-9">
                    <RequestTitle text={entry.request} />
                    <p className="text-muted">Choix du mode…</p>
                  </div>
                )
              case 'analysis':
                return (
                  <AnalysisExchange
                    key={entry.id}
                    orgId={orgId}
                    turn={entry.turn}
                    analysis={analysis}
                    line={lineOf(entry.id, entry.turn.request)}
                    tryAgain={
                      entry === entries.at(-1) &&
                      entry.turn.state.status === 'failed' &&
                      tryAgain(entry.id, entry.turn.request, entry.turn.state.code, () =>
                        analysis.drop(entry.id),
                      )
                    }
                  />
                )
              case 'mission':
                return (
                  <MissionExchange
                    key={entry.id}
                    orgId={orgId}
                    turn={entry.turn}
                    mission={mission}
                    line={lineOf(entry.id, entry.turn.request)}
                    tryAgain={
                      entry === entries.at(-1) &&
                      entry.turn.state.status === 'failed' &&
                      tryAgain(entry.id, entry.turn.request, entry.turn.state.code, () =>
                        mission.drop(entry.id),
                      )
                    }
                    onQuestion={(request) => {
                      if (!isBusy) void again(request, { mode: 'question', modelId: null })
                    }}
                    onMake={
                      canMake
                        ? (asked) => {
                            if (!isBusy) void guide.start({ ...asked, ...placeOf(discussion.id) })
                          }
                        : null
                    }
                  />
                )
              case 'proposal': {
                const { proposal } = entry
                const { request, asTable, choice } = proposal
                return (
                  <div key={entry.id} data-turn className="mb-9 scroll-mt-6">
                    <RequestTitle text={request} />
                    <ActionCard
                      orgId={orgId}
                      action={proposal.action}
                      busy={isBusy}
                      refusal={proposal.refusal}
                      onOpen={(candidate) => void open(proposal, candidate)}
                      onDescribe={() => void open(proposal, null, 'make_workflow')}
                      onAnswer={() => {
                        without(proposal.id)
                        // The person asks for an answer: nothing else is proposed.
                        void again(request, { mode: choice.mode, modelId: null }, { asTable })
                      }}
                    />
                  </div>
                )
              }
              case 'chat': {
                const { question, answer: given } = entry
                const elsewhere =
                  given?.kind === 'rag' && given.answer.status === 'verified'
                    ? given.answer.final.elsewhere
                    : undefined
                return (
                  <div key={entry.id}>
                    <RequestTitle text={question.content} />
                    {lineOf(entry.id, question.content)}
                    {given !== undefined && (
                      <ChartAsked value={asksForChart(question.content)}>
                        <Message
                          orgId={orgId}
                          message={given}
                          pending={chat.isStreaming && given === chat.messages.at(-1)}
                          canDownload={readsBases}
                        />
                      </ChartAsked>
                    )}
                    {elsewhere !== undefined &&
                      bases.canAdd &&
                      !bases.ids.includes(elsewhere.id) && (
                        <div role="status" className="mb-9 flex flex-wrap items-center gap-2">
                          <p className="wrap-anywhere">
                            La réponse est peut-être dans « {elsewhere.name} ».
                          </p>
                          <button
                            type="button"
                            aria-disabled={isBusy}
                            onClick={() => {
                              if (isBusy) return
                              bases.change([...bases.ids, elsewhere.id])
                              void again(
                                question.content,
                                { mode: 'question', modelId: null },
                                { base: elsewhere },
                              )
                            }}
                            className={`${BUTTON} aria-disabled:text-muted`}
                          >
                            Y chercher aussi
                          </button>
                        </div>
                      )}
                  </div>
                )
              }
            }
          })}
        </OpenedAnswerContext>
        </MakeAssistantContext>
        {guide.isOpen ? (
          <AssistantGuide
            orgId={orgId}
            guide={guide}
            files={{
              hasAny: hasFiles,
              canAdd: canAttach && !over,
              choose: files.choose,
              chooseExample: files.chooseExample,
            }}
            conversationId={discussion.id}
            isBusy={isAnswering || files.hasWaiting}
            wasTried={making !== null && tried === making.id}
            onWrite={() => setWriting((n) => n + 1)}
            onTry={(question) => void tryCard(question)}
            onMade={(id) => navigation?.open({ to: 'assistant', id })}
          />
        ) : (
          isHome &&
          !hasAttached && (
            <HomeChoices
              onMake={canMake ? () => void guide.start() : null}
              onChooseFiles={canAttach && readsBases ? files.choose : null}
              onApplications={navigation?.openApplications ?? null}
              waiting={
                canMake && guide.guide !== null
                  ? { name: nameOf(guide.guide), resume: guide.resume }
                  : null
              }
            />
          )
        )}
        {missing !== null && !hasFiles && (
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <p className="text-pretty text-warn">{basesNeeded(missing, canAttach)}</p>
            {missing.mode === 'question' && pickers.onCompanyData !== undefined && (
              <button type="button" onClick={pickers.onCompanyData} className={SMALL_BUTTON}>
                Données de l'entreprise
              </button>
            )}
          </div>
        )}
        {refusal !== null && (
          <p role="alert" className="text-pretty text-danger">
            {refusalMessage(refusal)}
          </p>
        )}
        {refused === null &&
          last === 'chat' &&
          chat.error !== null &&
          lastChat?.kind === 'user' &&
          !mayHaveActed(chat.messages.at(-1)) &&
          tryAgain(lastChat.id, lastChat.content, chat.error.code, chat.dropLast, chat.again)}
      </ConversationFrame>
    </>
  )
}

const placeOf = (id: string | null) => (id === null ? {} : { conversation_id: id })

/** Each question with its answer, which has the number that follows. */
function exchangesOf(messages: readonly ChatMessage[]): Entry[] {
  return messages.flatMap((message, i): Entry[] =>
    message.kind === 'user'
      ? [{ kind: 'chat', id: message.id, question: message, answer: messages.at(i + 1) }]
      : [],
  )
}

function basesNeeded({ mode }: ChoiceView, canAttach: boolean): string {
  // Only a question reads a file attached to the discussion.
  if (mode === 'question' && canAttach) return 'Joignez un fichier ou choisissez une base, puis envoyez.'
  return `${MODE_LABELS[mode]} : choisissez les bases à lire, puis envoyez.`
}

type Opened = Exclude<ForgeAction['kind'], 'ask_agent'>

function opened(
  message: string,
  kind: Opened,
  { screen }: ForgeAction,
  candidate: ActionCandidate | null,
): Omit<OpenedAction, 'thread_id' | 'knowledge_base_ids'> {
  return {
    message,
    kind,
    ...(kind === 'open_screen' && screen !== null ? { screen } : {}),
    ...(candidate === null ? {} : { target: candidate.kind, target_id: candidate.id }),
  }
}

function destinationOf(
  request: string,
  kind: Opened,
  { screen }: ForgeAction,
  candidate: ActionCandidate | null,
  answers: readonly (string | null)[],
): Destination | null {
  switch (kind) {
    case 'open_screen':
      return screen === null || screen === 'regular_tasks' ? null : { to: 'screen', screen }
    case 'make_workflow':
      return { to: 'describe', need: request }
    case 'make_agent':
      return { to: 'new_agent', instructions: request }
    case 'launch':
      return candidate === null ? null : { to: 'launch', workflowId: candidate.id, answers }
    case 'find':
      return candidate === null
        ? null
        : {
            to: 'item',
            kind: candidate.kind,
            id: candidate.id,
            knowledgeBaseId: candidate.knowledge_base_id,
          }
  }
}
