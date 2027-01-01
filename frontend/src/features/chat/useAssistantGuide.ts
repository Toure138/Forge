import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type AssistantDraft,
  type AssistantGuideView,
  type GuideStart,
  answerAssistantGuide,
  cancelAssistantGuide,
  getAssistantGuide,
  goBackInAssistantGuide,
  makeAssistant,
  saveAssistantDraft,
  startAssistantGuide,
} from '../../lib/api'
import { type Refusal, refusalOf } from './refusal'

const LOST = 'network_error'
/** What is shown is no longer what the server has. */
const STALE: readonly string[] = ['guide_changed', 'guide_not_found']

/**
 * The assistant that the person is making in the discussion (spec 049). The server keeps it: it is
 * found again after a reload, or on another device. One action at a time; a failure changes nothing.
 */
export function useAssistantGuide(orgId: string, enabled: boolean) {
  const [guide, setGuide] = useState<AssistantGuideView | null>(null)
  /** Shown in the discussion; otherwise, only offered to be taken up again. */
  const [isOpen, setIsOpen] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  /** Whether one is not over is known, or cannot be. */
  const [isRead, setIsRead] = useState(false)
  const [refusal, setRefusal] = useState<Refusal | null>(null)
  /** Another one is not over: what was asked waits for the choice of the person. */
  const [waiting, setWaiting] = useState<GuideStart | null>(null)
  /** Chosen by the person after a failure: it goes on with the next questions. */
  const model = useRef<string | undefined>(undefined)
  /** What failed, as it was asked. */
  const failed = useRef<(() => Promise<AssistantGuideView>) | null>(null)
  const running = useRef(false)
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const read = useCallback(async () => {
    const { guide: found } = await getAssistantGuide(orgId)
    if (alive.current) setGuide(found !== null && found.agent_id === null ? found : null)
  }, [orgId])
  useEffect(() => {
    // Nothing is said of a failure: the person has not asked for it.
    if (!enabled) return
    void read()
      .catch(() => undefined)
      .then(() => alive.current && setIsRead(true))
  }, [enabled, read])

  /** Null: refused, or already busy. */
  const act = async <T,>(action: () => Promise<T>): Promise<T | null> => {
    if (running.current) return null
    running.current = true
    setIsBusy(true)
    setRefusal(null)
    try {
      return await action()
    } catch (error) {
      const why = refusalOf(error, LOST)
      if (STALE.includes(why.code)) await read().catch(() => undefined)
      if (alive.current) setRefusal(why)
      return null
    } finally {
      running.current = false
      if (alive.current) setIsBusy(false)
    }
  }
  const change = async (action: () => Promise<AssistantGuideView>): Promise<boolean> => {
    const next = await act(action)
    failed.current = next === null ? action : null
    if (next !== null) setGuide(next)
    return next !== null
  }

  const start = async (from: GuideStart = {}): Promise<boolean> => {
    if (guide !== null && from.replace !== true) {
      // Nothing written yet: there is nothing to lose.
      const begun = guide.draft !== null || guide.turns.length > 1
      if (begun) {
        setWaiting(from)
        setIsOpen(true)
        return true
      }
      from = { ...from, replace: true }
    }
    setWaiting(null)
    setIsOpen(true)
    // A failure stays in sight, with what can be done next.
    return change(() => startAssistantGuide(orgId, { ...from, model_id: model.current }))
  }

  return {
    guide,
    isOpen,
    isBusy,
    isRead,
    refusal,
    waiting,
    start,
    resume: () => {
      setWaiting(null)
      setIsOpen(true)
    },
    answer: (text: string, conversationId: string | null) =>
      guide === null
        ? Promise.resolve(false)
        : change(() => answerAssistantGuide(orgId, guide.revision, text, conversationId, model.current)),
    /** The same again, with another model if one is given (spec 058, FR-10). */
    again: (modelId?: string) => {
      if (modelId !== undefined) model.current = modelId
      const action = failed.current
      if (action === null) return
      setIsOpen(true)
      void change(action)
    },
    back: () =>
      guide !== null && change(() => goBackInAssistantGuide(orgId, guide.revision)),
    save: (draft: AssistantDraft) =>
      guide === null
        ? Promise.resolve(false)
        : change(() => saveAssistantDraft(orgId, guide.revision, draft)),
    /** The id of the assistant. */
    make: async (): Promise<string | null> => {
      if (guide === null) return null
      const made = await act(() => makeAssistant(orgId, guide.revision))
      if (made === null) return null
      setGuide(null)
      setIsOpen(false)
      return made.agent_id
    },
    cancel: async () => {
      const done = await act(async () => {
        await cancelAssistantGuide(orgId)
        return true
      })
      if (done === null) return
      setGuide(null)
      setWaiting(null)
      setIsOpen(false)
    },
    /** Kept by the server: only out of sight. */
    close: () => {
      setWaiting(null)
      setIsOpen(false)
      setRefusal(null)
    },
  }
}

export type AssistantGuideOf = ReturnType<typeof useAssistantGuide>
