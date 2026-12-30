import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, type CopilotAccess, type ModelRef, type SpendingRefusal } from '../lib/api'
import { errorMessage } from '../lib/errors'
import {
  type CopilotAsk,
  type CopilotFinal,
  type CopilotOrganization,
  type CopilotSetup,
  type InForge,
  type PageLevel,
  ask,
  cutLink,
  getSetup,
  listModels,
  listOrganizations,
  whereToAsk,
} from './copilotApi'
import { type OpenedPage, type Refusal, openPage } from './pageAccess'
import { allowAgain, forbid, keepLevel, levelOf, ownSites } from './siteLevels'
import { GESTURE, LINK, ORGANIZATION } from './storageKeys'
import type { UsableModels } from '../lib/api'

export type PageState =
  | { status: 'none' }
  | { status: 'reading' }
  | { status: 'refused'; refusal: Refusal }
  | { status: 'failed'; message: string }
  | { status: 'ready'; page: OpenedPage; level: PageLevel | null }

export interface Exchange {
  key: number
  question: string
  /** Of the page that went with it. */
  site: string | null
  threadId: string | null
  /** `elsewhere`: done in Forge, unless the person wants an answer here. */
  status: 'running' | 'done' | 'stopped' | 'failed' | 'elsewhere'
  inForge: InForge | null
  /** The draft, replaced by the checked answer. */
  text: string
  final: CopilotFinal | null
  error: string | null
}

export type ModelsState =
  | { status: 'loading' }
  | { status: 'failed'; message: string }
  | { status: 'ready'; models: UsableModels }

export type LinkState = 'loading' | 'unlinked' | 'linked'

const NO_PAGE: PageState = { status: 'none' }

function toGesture(value: unknown): number | null {
  return typeof value === 'object' &&
    value !== null &&
    'tabId' in value &&
    typeof value.tabId === 'number'
    ? value.tabId
    : null
}

function describe(error: unknown): string {
  const spending: SpendingRefusal | null = error instanceof ApiError ? error.spending : null
  return errorMessage(error, spending === null ? {} : { spending })
}

/**
 * The state of the panel (spec 042, plan « Frontend »). The text of a page lives here and nowhere
 * else: neither in the storage of the browser nor in an address. It is the same variable that is
 * shown and that leaves (FR-6).
 */
export function useCopilot() {
  const [link, setLink] = useState<LinkState>('loading')
  const [organizations, setOrganizations] = useState<CopilotOrganization[]>([])
  const [orgId, setOrgId] = useState<string | null>(null)
  const [setup, setSetup] = useState<CopilotSetup | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const [page, setPage] = useState<PageState>(NO_PAGE)
  const [bases, setBases] = useState<readonly string[]>([])
  const [models, setModels] = useState<ModelsState>({ status: 'loading' })
  const [chosenModel, setChosenModel] = useState<string | null>(null)
  const [model, setModel] = useState<ModelRef | null>(null)
  const [threadId, setThreadId] = useState<string | null>(null)
  const [exchanges, setExchanges] = useState<readonly Exchange[]>([])
  const [mySites, setMySites] = useState<readonly string[]>([])
  const running = useRef<AbortController | null>(null)
  const lastKey = useRef(0)
  /** The number of the last reading of a page: a slower one before it is dropped. */
  const reading = useRef(0)

  // --- the link and the organization ---

  const unlink = useCallback(() => {
    running.current?.abort()
    reading.current++
    setLink('unlinked')
    setSetup(null)
    setPage(NO_PAGE)
    setExchanges([])
    setThreadId(null)
    setModel(null)
    setBases([])
  }, [])

  const connect = useCallback(async () => {
    setFailure(null)
    const { [LINK]: token } = await chrome.storage.local.get(LINK)
    if (typeof token !== 'string') return unlink()
    setLink('linked')
    try {
      const mine = await listOrganizations()
      const { [ORGANIZATION]: last } = await chrome.storage.local.get(ORGANIZATION)
      setOrganizations(mine)
      setOrgId((mine.find((o) => o.id === last) ?? mine[0])?.id ?? null)
      setMySites(await ownSites())
    } catch (error) {
      setFailure(describe(error))
    }
  }, [unlink])

  useEffect(() => {
    void connect()
    const onChanged = (changes: chrome.Changes, area: string) => {
      if (area !== 'local' || !(LINK in changes)) return
      if (changes[LINK].newValue === undefined) unlink()
      else void connect()
    }
    chrome.storage.onChanged.addListener(onChanged)
    return () => chrome.storage.onChanged.removeListener(onChanged)
  }, [connect, unlink])

  useEffect(() => {
    if (orgId === null) return
    let isCurrent = true
    getSetup(orgId).then(
      (read) => isCurrent && setSetup(read),
      (error: unknown) => isCurrent && setFailure(describe(error)),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId])

  // --- the page ---

  const open = useCallback(
    async (tabId: number) => {
      if (orgId === null) return
      const turn = ++reading.current
      const show = (state: PageState) => {
        if (turn === reading.current) setPage(state)
      }
      show({ status: 'reading' })
      try {
        let access: CopilotAccess = 'off'
        const read = await openPage(tabId, async () => {
          const now = await getSetup(orgId)
          setSetup(now)
          setFailure(null)
          access = now.access
          if (access === 'off') throw new ApiError(403, 'copilot_off', 'Off.')
          return {
            forbidden: [...now.forbidden_sites, ...(await ownSites())],
            actionSites: now.may_act ? now.action_sites : [],
          }
        })
        if ('refusal' in read) return show({ status: 'refused', refusal: read.refusal })
        const level = await levelOf(read.site)
        show({ status: 'ready', page: read, level })
      } catch (error) {
        show({ status: 'failed', message: describe(error) })
      }
    },
    [orgId],
  )

  // The gesture is taken once: the panel opened again by itself, or another tab, reads nothing.
  useEffect(() => {
    if (link !== 'linked' || orgId === null) return
    const take = async () => {
      const { [GESTURE]: given } = await chrome.storage.session.get(GESTURE)
      const tabId = toGesture(given)
      if (tabId === null) return
      await chrome.storage.session.remove(GESTURE)
      await open(tabId)
    }
    void take()
    const onChanged = (changes: chrome.Changes, area: string) => {
      if (area === 'session' && changes[GESTURE]?.newValue !== undefined) void take()
    }
    chrome.storage.onChanged.addListener(onChanged)
    return () => chrome.storage.onChanged.removeListener(onChanged)
  }, [link, orgId, open])

  const removePage = () => {
    reading.current++
    setPage(NO_PAGE)
  }

  const chooseLevel = (level: PageLevel) => {
    if (page.status !== 'ready') return
    setPage({ ...page, level })
    void keepLevel(page.page.site, level)
  }

  const forbidSite = async () => {
    if (page.status !== 'ready') return
    const { site } = page.page
    removePage()
    setMySites(await forbid(site))
  }

  // --- the model ---

  const isConfidential = page.status === 'ready' && page.level === 'confidential'
  const isNew = threadId === null
  const isOpen = setup !== null && setup.access !== 'off'
  useEffect(() => {
    if (orgId === null || !isOpen || !isNew) return
    let isCurrent = true
    setModels({ status: 'loading' })
    listModels(orgId, bases, isConfidential).then(
      (usable) => isCurrent && setModels({ status: 'ready', models: usable }),
      (error: unknown) => isCurrent && setModels({ status: 'failed', message: describe(error) }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, isOpen, isNew, bases, isConfidential])

  const usable = models.status === 'ready' ? models.models : null
  // The one chosen, or the default of the organization: never another one in silence (FR-13).
  const selected =
    usable?.models.find((m) => m.id === (chosenModel ?? usable.default_model_id)) ??
    (usable?.models.length === 1 && chosenModel === null ? usable.models[0] : undefined)

  // --- the conversation ---

  const isRunning = exchanges.at(-1)?.status === 'running'
  const isLevelAllowed = !isConfidential || setup?.access === 'confidential'
  const canAsk =
    isOpen &&
    !isRunning &&
    isLevelAllowed &&
    page.status !== 'reading' &&
    (isNew ? selected !== undefined : true) &&
    (page.status === 'ready' ? page.level !== null : bases.length > 0)

  /** The question comes back when it was refused before anything was created. */
  const send = async (
    question: string,
    /** One that is done in Forge, and is asked here all the same. */
    hereAllTheSame?: Exchange,
  ): Promise<{ refused: string } | null> => {
    if (!canAsk || orgId === null || question.trim() === '') return null
    const shared =
      page.status === 'ready' && page.level !== null
        ? { site: page.page.site, title: page.page.title, text: page.page.text, level: page.level }
        : null
    const body: CopilotAsk = { question, page: shared }
    if (threadId !== null) body.thread_id = threadId
    else {
      body.knowledge_base_ids = [...bases]
      body.model_id = selected?.id
    }
    const controller = new AbortController()
    running.current = controller
    const key = hereAllTheSame?.key ?? ++lastKey.current
    const change = (update: (exchange: Exchange) => Exchange) =>
      setExchanges((all) => all.map((one) => (one.key === key ? update(one) : one)))
    const started: Exchange = {
      key,
      question,
      site: shared?.site ?? null,
      threadId,
      status: 'running',
      inForge: hereAllTheSame?.inForge ?? null,
      text: '',
      final: null,
      error: null,
    }
    // Asked again, it is the last one.
    setExchanges((all) => [...all.filter((one) => one.key !== key), started])
    let isCreated = false
    try {
      if (hereAllTheSame === undefined) {
        const choice = {
          question,
          with_page: shared !== null,
          confidential_page: shared?.level === 'confidential',
          knowledge_base_ids: [...bases],
          ...(threadId === null ? {} : { thread_id: threadId }),
        }
        const inForge = await whereToAsk(orgId, choice, controller.signal)
        if (inForge !== null) {
          change((one) => ({ ...one, status: 'elsewhere', inForge }))
          return null
        }
      }
      for await (const event of ask(orgId, body, controller.signal)) {
        switch (event.type) {
          case 'metadata':
            isCreated = true
            setThreadId(event.thread_id)
            setModel(event.model)
            change((one) => ({ ...one, threadId: event.thread_id }))
            break
          case 'token':
            change((one) => ({ ...one, text: one.text + event.text }))
            break
          case 'final':
            change((one) => ({ ...one, status: 'done', text: event.text, final: event }))
            break
          case 'error':
            // The draft was not checked: it goes with the error.
            change((one) => ({ ...one, status: 'failed', text: '', error: describe(event) }))
            break
        }
      }
      // Cut before its end: nothing unchecked is left.
      change((one) =>
        one.status === 'running' ? { ...one, status: 'failed', text: '', error: describe(null) } : one,
      )
    } catch (error) {
      if (controller.signal.aborted) {
        change((one) => (one.status === 'running' ? { ...one, status: 'stopped', text: '' } : one))
      } else if (isCreated) {
        change((one) => ({ ...one, status: 'failed', text: '', error: describe(error) }))
      } else if (hereAllTheSame !== undefined) {
        change((one) => ({ ...one, status: 'elsewhere', error: describe(error) }))
      } else {
        setExchanges((all) => all.filter((one) => one.key !== key))
        return { refused: describe(error) }
      }
    }
    return null
  }

  const startAgain = () => {
    running.current?.abort()
    setExchanges([])
    setThreadId(null)
    setModel(null)
  }

  const chooseOrganization = (id: string) => {
    if (id === orgId) return
    startAgain()
    removePage()
    setBases([])
    setChosenModel(null)
    setSetup(null)
    setFailure(null)
    setOrgId(id)
    void chrome.storage.local.set({ [ORGANIZATION]: id })
  }

  return {
    link,
    organizations,
    orgId,
    chooseOrganization,
    setup,
    failure,
    retry: () => void connect(),
    page,
    removePage,
    chooseLevel,
    isLevelAllowed,
    forbidSite,
    mySites,
    allowSite: async (site: string) => setMySites(await allowAgain(site)),
    bases,
    setBases,
    models,
    selected: isNew ? selected : model,
    chooseModel: setChosenModel,
    isNew,
    exchanges,
    isRunning,
    canAsk,
    send,
    stop: () => running.current?.abort(),
    startAgain,
    cut: async () => {
      await cutLink().catch(() => undefined)
      unlink()
    },
  }
}

export type Copilot = ReturnType<typeof useCopilot>
