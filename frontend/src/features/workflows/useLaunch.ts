import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type LaunchPreview,
  type LaunchRequest,
  WORKFLOW_AGENT,
  getWorkflow,
  previewLaunch,
} from '../../lib/api'
import { codeOf } from '../agents/useConfiguredAgents'
import { type Refusal, refusalOf } from '../chat/refusal'
import { useUsableModels } from '../chat/useUsableModels'
import { carryAnswers } from './launchAnswers'

export type LaunchScreen =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /** Nothing can be shown before the person chooses another model than the default (FR-13). */
  | { status: 'needs_model'; code: string; knowledgeBaseIds: string[] }
  /** `outdated`: what is shown was refused, and could not be read again yet. */
  | { status: 'ready'; preview: LaunchPreview; answers: string[]; outdated: boolean }

/** The refusals that another model may lift. */
const CHOOSE_A_MODEL: ReadonlySet<string> = new Set([
  'agent_default_model_unavailable',
  'default_model_unavailable',
  'model_not_allowed',
  'model_not_confidential',
])

const WORKFLOW_MODELS = { kind: 'builtin', name: WORKFLOW_AGENT } as const

/**
 * What a launch shows, and the agreement to it (FR-9 to FR-13). The agreement is about what is on
 * the screen: it carries its fingerprint, and never that of a screen replaced since. After any
 * refusal the answers stay; after `launch_changed`, the new screen takes the place of the old one.
 *
 * `start` launches, and throws the refusal of the server.
 */
export function useLaunch(
  orgId: string,
  workflowId: string,
  start: (name: string, launch: LaunchRequest) => Promise<void>,
) {
  const [screen, setScreen] = useState<LaunchScreen>({ status: 'loading' })
  const [refusal, setRefusal] = useState<Refusal | null>(null)
  /** The model whose maximum cost is being worked out. */
  const [pendingModel, setPendingModel] = useState<string | null>(null)
  const [launching, setLaunching] = useState(false)
  /** The model chosen here; without one, the default, which may change. */
  const chosen = useRef<string | undefined>(undefined)
  /** Only the last request counts: an answer that comes late changes nothing. */
  const last = useRef(0)
  /** A ref: two clicks launch once. */
  const busy = useRef(false)

  const show = useCallback((preview: LaunchPreview) => {
    setScreen((current) => ({
      status: 'ready',
      preview,
      answers:
        current.status === 'ready'
          ? carryAnswers(current.preview.questions, current.answers, preview.questions)
          : preview.questions.map(() => ''),
      outdated: false,
    }))
  }, [])

  useEffect(() => {
    const request = ++last.current
    const isLast = () => request === last.current
    const open = async () => {
      try {
        const preview = await previewLaunch(orgId, workflowId)
        if (isLast()) show(preview)
      } catch (error) {
        const code = codeOf(error)
        if (!CHOOSE_A_MODEL.has(code)) {
          if (isLast()) setScreen({ status: 'error', code })
          return
        }
        // The models depend on the bases I can read, which this refusal does not give.
        const workflow = await getWorkflow(orgId, workflowId)
        const readable = workflow.knowledge_bases.filter((base) => base.name !== null)
        const knowledgeBaseIds = readable.map((base) => base.id)
        if (isLast()) setScreen({ status: 'needs_model', code, knowledgeBaseIds })
      }
    }
    open().catch((error: unknown) => {
      if (isLast()) setScreen({ status: 'error', code: codeOf(error) })
    })
    return () => {
      last.current += 1
    }
  }, [orgId, workflowId, show])

  /** Reads the screen again; the refusal, or null once it is shown. */
  const refresh = async (modelId: string | undefined): Promise<Refusal | null> => {
    const request = ++last.current
    try {
      const preview = await previewLaunch(orgId, workflowId, modelId)
      if (request === last.current) show(preview)
      return null
    } catch (error) {
      return request === last.current ? refusalOf(error, 'unknown') : null
    }
  }

  const readable =
    screen.status === 'ready'
      ? screen.preview.knowledge_bases.map((base) => base.id)
      : screen.status === 'needs_model'
        ? screen.knowledgeBaseIds
        : []
  const { state: models, reload: reloadModels } = useUsableModels(
    orgId,
    WORKFLOW_MODELS,
    readable,
  )

  /** The maximum cost is that of the model: worked out again by the server. */
  const chooseModel = async (modelId: string) => {
    if (busy.current) return
    setPendingModel(modelId)
    setRefusal(null)
    const request = last.current + 1
    const refused = await refresh(modelId)
    if (request !== last.current) return
    setPendingModel(null)
    if (refused === null) chosen.current = modelId
    else setRefusal(refused) // what is shown is still that of the model before
  }

  const answer = (index: number, text: string) =>
    setScreen((current) =>
      current.status === 'ready'
        ? { ...current, answers: current.answers.with(index, text) }
        : current,
    )

  /** What is shown is no longer true: the new one, with the answers. */
  const showAgain = async (reason: Refusal | null) => {
    const refused = await refresh(chosen.current)
    if (refused !== null) {
      setScreen((current) =>
        current.status === 'ready' ? { ...current, outdated: true } : current,
      )
    }
    setRefusal(refused ?? reason)
    reloadModels()
  }

  const launch = async () => {
    if (screen.status !== 'ready' || pendingModel !== null || busy.current) return
    const { preview, answers, outdated } = screen
    busy.current = true
    setLaunching(true)
    setRefusal(null)
    try {
      if (outdated) {
        await showAgain({ code: 'launch_changed' })
        return
      }
      await start(preview.name, {
        model_id: preview.model.id,
        fingerprint: preview.fingerprint,
        answers,
      })
    } catch (error) {
      const refused = refusalOf(error, 'unknown')
      if (refused.code === 'launch_changed') await showAgain(refused)
      else setRefusal(refused)
      if (CHOOSE_A_MODEL.has(refused.code)) reloadModels()
    } finally {
      busy.current = false
      setLaunching(false)
    }
  }

  return { screen, models, pendingModel, launching, refusal, answer, chooseModel, launch }
}
