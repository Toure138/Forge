import { useCallback, useEffect, useRef, useState } from 'react'
import type { ModelRef } from '../lib/api'
import { errorMessage, messageFor } from '../lib/errors'
import {
  type CopilotActed,
  type Origin,
  type PageAction,
  type ProposedAction,
  endActions,
  getSetup,
  proposeActions,
} from './copilotApi'
import type { Done, FormSeen, SeenElement } from './hands'
import { type OpenedPage, isActionSite, toHands } from './pageAccess'
import { engages, forbidden, forbiddenValue } from './rules'
import { isForbidden, ownSites } from './siteLevels'
import type { Copilot } from './useCopilot'

export interface HandItem {
  /** Its number in the list, and on its outline in the page. */
  tag: string
  element: SeenElement
  kind: PageAction
  value: string
  origin: Origin | null
  source: ProposedAction['source']
  flagged: boolean
  engaging: boolean
  /** Why the value typed by the person cannot be written. */
  problem: string | null
  state: 'waiting' | 'doing' | 'declined' | Done
}

export type HandsState =
  | { step: 'idle' }
  | { step: 'asking' }
  | { step: 'proposed'; items: HandItem[]; byHand: string[]; model: ModelRef; refused: string | null }
  | { step: 'acting'; items: HandItem[] }
  | { step: 'confirming'; items: HandItem[]; item: HandItem; form: FormSeen; site: string }
  | {
      step: 'over'
      items: HandItem[]
      ending: CopilotActed['ending']
      /** What the page announced by itself, after a click. */
      said: string[]
      canUndo: boolean
      undone: { restored: number; kept: number } | null
      /** Why it is no longer allowed, when that is what stopped it. */
      message: string | null
    }

const IDLE: HandsState = { step: 'idle' }
/** The time that a page has to answer a click. */
const ANSWER_MS = 800
const KINDS: Readonly<Record<SeenElement['kind'], readonly PageAction[]>> = {
  text: ['fill', 'scroll'],
  long_text: ['fill', 'scroll'],
  number: ['fill', 'scroll'],
  date: ['fill', 'scroll'],
  choice: ['choose', 'scroll'],
  check: ['check', 'uncheck', 'scroll'],
  button: ['click', 'scroll'],
}
const MOST_ACTIONS = 10

/** Why this value cannot be written in this field; null: it can. */
export function valueProblem({ kind, options }: SeenElement, value: string): string | null {
  if (forbiddenValue(kind, value) !== null) return 'Cette valeur ne peut pas être écrite par le copilote.'
  if (kind === 'choice') return options.includes(value) ? null : 'Choisissez une valeur de la liste.'
  if (kind === 'number' && !/^-?\d+(\.\d+)?$/.test(value)) return 'Écrivez un nombre.'
  if (kind === 'date' && !/^\d{4}-\d{2}-\d{2}$/.test(value)) return 'Choisissez une date.'
  if (kind !== 'long_text' && /\n/.test(value)) return 'Une seule ligne est possible.'
  return value.length > (kind === 'long_text' ? 5_000 : 200) ? 'Ce texte est trop long.' : null
}

const isWritten = (kind: PageAction) => kind === 'fill' || kind === 'choose'

/**
 * What Forge proposed, judged here as if it were hostile (ADR-0036): null when it does not hold
 * with what was shown to it. What only the person may do leaves the list.
 */
function judged(actions: readonly ProposedAction[], elements: readonly SeenElement[]) {
  if (actions.length > MOST_ACTIONS) return null
  const items: HandItem[] = []
  const byHand: SeenElement[] = []
  const seen = new Set<number>()
  for (const { element: n, kind, value, origin, source, flagged } of actions) {
    const element = elements.find((one) => one.n === n)
    if (element === undefined || !KINDS[element.kind].includes(kind)) return null
    if (kind !== 'scroll' && seen.has(n)) return null
    if (kind !== 'scroll') seen.add(n)
    if (isWritten(kind) && origin === null) return null
    if (forbidden(element) !== null || (isWritten(kind) && forbiddenValue(element.kind, value) !== null)) {
      byHand.push(element)
      continue
    }
    if (isWritten(kind) && valueProblem(element, value) !== null) return null
    items.push({
      tag: '',
      element,
      kind,
      value,
      origin,
      source,
      flagged,
      engaging: kind !== 'scroll' && engages(element),
      problem: null,
      state: 'waiting',
    })
  }
  // What engages comes last, each with its own agreement.
  const ordered = [...items.filter((one) => !one.engaging), ...items.filter((one) => one.engaging)]
  return { items: ordered.map((one, at) => ({ ...one, tag: String(at + 1) })), byHand }
}

export const nameOf = (element: Pick<SeenElement, 'label' | 'kind'>) =>
  element.label || (element.kind === 'button' ? 'Bouton sans nom' : 'Champ sans nom')

/**
 * From a request to its end (spec 043, plan P3 to P5): propose, show, agree, do one by one, confirm
 * what engages, undo, forget. The values live here and in the page, nowhere else.
 */
export function useHands(copilot: Copilot) {
  const { orgId, setup, page, bases, selected } = copilot
  const [state, setState] = useState<HandsState>(IDLE)
  const opened = page.status === 'ready' ? page.page : null
  const level = page.status === 'ready' ? page.level : null
  const asking = useRef<AbortController | null>(null)
  /** Of the list being done: whether it must stop, and the answer to a confirmation. */
  const run = useRef<{ isStopped: boolean; answer: ((agreed: boolean) => void) | null } | null>(null)
  /** The page of now, and whether its list was already agreed on or undone: a second click does nothing. */
  const here = useRef<{ page: OpenedPage; isTaken: boolean } | null>(null)
  /** What is left to tell Forge, once. */
  const untold = useRef<CopilotActed | null>(null)

  const tell = useCallback(
    async (change: Partial<CopilotActed> = {}) => {
      const acted = untold.current
      untold.current = null
      if (acted !== null && orgId !== null) {
        await endActions(orgId, { ...acted, ...change }).catch(() => undefined)
      }
    },
    [orgId],
  )

  // Another page, or none: everything stops, and the page is forgotten.
  useEffect(() => {
    if (opened === null || opened.elements === null) return
    here.current = { page: opened, isTaken: false }
    return () => {
      here.current = null
      asking.current?.abort()
      if (run.current !== null) {
        run.current.isStopped = true
        run.current.answer?.(false)
        run.current = null
      }
      void tell()
      void toHands(opened.tabId, { do: 'forget' })
      setState(IDLE)
    }
  }, [opened, tell])

  const isBusy = state.step !== 'idle'
  const canAct =
    opened !== null &&
    opened.elements !== null &&
    opened.elements.length > 0 &&
    level !== null &&
    copilot.isLevelAllowed &&
    !copilot.isRunning &&
    selected != null &&
    !isBusy

  /** Why it was refused before anything was shown; null: there is something to look at. */
  const propose = async (question: string): Promise<{ refused: string } | null> => {
    if (!canAct || orgId === null || opened.elements === null || selected == null) return null
    const { elements } = opened
    const controller = new AbortController()
    asking.current = controller
    setState({ step: 'asking' })
    try {
      const proposal = await proposeActions(
        orgId,
        {
          question,
          page: { site: opened.site, title: opened.title, text: opened.text, level },
          elements: elements.map(({ n, kind, label, options, filled, ...one }) => ({
            n,
            kind,
            label,
            options,
            filled,
            blocked: forbidden({ kind, label, signs: one.signs }) !== null,
          })),
          knowledge_base_ids: [...bases],
          model_id: selected.id,
        },
        controller.signal,
      )
      if (controller.signal.aborted) return null
      const read = judged(proposal.actions, elements)
      if (read === null) throw Object.assign(new Error('Refused.'), { code: 'copilot_no_proposal' })
      const hand = [...read.byHand, ...elements.filter(({ n }) => proposal.by_hand.includes(n))]
      const byHand = [...new Set(hand.map(nameOf))]
      if (read.items.length === 0 && byHand.length === 0) {
        setState(IDLE)
        return { refused: messageFor('copilot_no_proposal') }
      }
      await mark(opened, read.items)
      if (controller.signal.aborted) return null
      setState({ step: 'proposed', items: read.items, byHand, model: proposal.model, refused: null })
      return null
    } catch (error) {
      if (controller.signal.aborted) {
        setState((now) => (now.step === 'asking' ? IDLE : now))
        return null
      }
      setState(IDLE)
      return { refused: errorMessage(error) }
    }
  }

  const change = (tag: string, update: (item: HandItem) => HandItem | null) => {
    if (state.step !== 'proposed' || opened === null) return
    const items = state.items.flatMap((one) => (one.tag === tag ? (update(one) ?? []) : one))
    setState({ ...state, items, refused: null })
    if (items.length !== state.items.length) void mark(opened, items)
  }

  /** Corrected by the person, a value is theirs. */
  const edit = (tag: string, value: string) =>
    change(tag, (one) => ({
      ...one,
      value,
      origin: 'person',
      source: null,
      flagged: false,
      problem: valueProblem(one.element, value),
    }))

  const cancel = async () => {
    if (state.step !== 'proposed' || opened === null) return
    untold.current = counted([], 'declined', state.model.id)
    setState(IDLE)
    await Promise.all([tell(), mark(opened, [])])
  }

  /** The agreement on the list. Chrome wants its question asked during the gesture. */
  const accept = async () => {
    if (state.step !== 'proposed' || opened === null || orgId === null) return
    const { items, model } = state
    if (items.length === 0 || items.some((one) => one.problem !== null)) return
    const mine = here.current
    if (mine === null || mine.isTaken) return
    mine.isTaken = true
    const { origin } = new URL(opened.address)
    const isGiven = await chrome.permissions
      .request({ origins: [`${origin}/*`] })
      .catch(() => false)
    // Another page was given while Chrome was asking.
    if (here.current !== mine) return
    mine.isTaken = false
    if (!isGiven) {
      setState({ ...state, refused: "Chrome n'a pas l'autorisation d'agir sur ce site." })
      return
    }
    await perform(opened, orgId, items, model.id)
  }

  const perform = async (
    on: OpenedPage,
    organization: string,
    given: readonly HandItem[],
    modelId: string,
  ) => {
    const mine = { isStopped: false, answer: null as ((agreed: boolean) => void) | null }
    run.current = mine
    let items = [...given]
    let ending: CopilotActed['ending'] = 'done'
    let hasEngaged = false
    let said: string[] = []
    /** Nothing of it is shown any more once another page was given. */
    const show = (next: HandsState) => {
      if (run.current === mine) setState(next)
    }
    const set = (tag: string, next: HandItem['state']) => {
      items = items.map((one) => (one.tag === tag ? { ...one, state: next } : one))
      show({ step: 'acting', items })
    }
    show({ step: 'acting', items })
    let refusal = await whyNot(organization, on)
    if (refusal === null) await toHands(on.tabId, { do: 'start' })
    for (const { tag } of given) {
      if (refusal !== null) ending = 'stopped'
      if (mine.isStopped) ending = 'stopped'
      if (ending !== 'done') break
      const item = items.find((one) => one.tag === tag)!
      if (!(await isStillThere(on))) {
        ending = 'changed'
        break
      }
      // The rules once more, on the very thing about to be done.
      const isAllowed =
        forbidden(item.element) === null &&
        (!isWritten(item.kind) || valueProblem(item.element, item.value) === null)
      if (!isAllowed) {
        set(tag, 'declined')
        continue
      }
      if (item.engaging) {
        const form = await toHands(on.tabId, { do: 'form', n: item.element.n })
        if (!form) {
          set(tag, 'changed')
          ending = 'changed'
          break
        }
        const agreed = new Promise<boolean>((resolve) => {
          mine.answer = resolve
        })
        show({ step: 'confirming', items, item, form, site: on.site })
        const isAgreed = await agreed
        mine.answer = null
        if (mine.isStopped) {
          ending = 'stopped'
          set(tag, 'declined')
          break
        }
        if (!isAgreed) {
          set(tag, 'declined')
          continue
        }
        // What was shown is what leaves, on the same page, still allowed.
        const now = await toHands(on.tabId, { do: 'form', n: item.element.n })
        refusal = await whyNot(organization, on)
        if (refusal !== null || JSON.stringify(now) !== JSON.stringify(form) || !(await isStillThere(on))) {
          set(tag, 'changed')
          ending = refusal === null ? 'changed' : 'stopped'
          break
        }
        hasEngaged = true
      }
      set(tag, 'doing')
      const { n } = item.element
      const done =
        (await toHands(on.tabId, { do: 'act', n, kind: item.kind, value: item.value })) ??
        (item.kind === 'click' ? 'uncertain' : 'changed')
      set(tag, done)
      if (done === 'changed' || done === 'unseen') ending = 'changed'
      if (done === 'interrupted') ending = 'stopped'
      if (item.kind === 'click' && (done === 'done' || done === 'uncertain')) {
        await new Promise((resolve) => setTimeout(resolve, ANSWER_MS))
        said = (await toHands(on.tabId, { do: 'said' })) ?? said
      }
    }
    const acted = counted(items, ending, modelId)
    // Another page was given meanwhile: this one is over, and was forgotten.
    if (run.current !== mine) {
      await endActions(organization, acted).catch(() => undefined)
      return
    }
    run.current = null
    const canUndo = !hasEngaged && items.some((one) => isChange(one) && isMade(one))
    untold.current = acted
    await toHands(on.tabId, { do: 'mark', marks: [] })
    if (!canUndo) await tell()
    setState({ step: 'over', items, ending, said, canUndo, undone: null, message: refusal })
  }

  const stop = () => {
    asking.current?.abort()
    if (run.current === null) return
    run.current.isStopped = true
    run.current.answer?.(false)
  }

  const undo = async () => {
    const mine = here.current
    if (state.step !== 'over' || !state.canUndo || opened === null || mine === null || mine.isTaken) return
    mine.isTaken = true
    const undone = (await toHands(opened.tabId, { do: 'undo' })) ?? { restored: 0, kept: 0 }
    await tell({ undone: undone.restored > 0 })
    if (here.current !== mine) return
    mine.isTaken = false
    setState({ ...state, canUndo: false, undone })
  }

  return {
    state,
    canAct,
    /** This browser must be linked again before it acts here. */
    needsNewLink:
      opened !== null && setup?.needs_new_link === true && isActionSite(opened.site, setup.action_sites),
    isBusy,
    propose,
    edit,
    remove: (tag: string) => change(tag, () => null),
    accept,
    cancel,
    confirm: (isAgreed: boolean) => run.current?.answer?.(isAgreed),
    stop,
    undo,
    /** The page was changed: another request needs another gesture. */
    close: () => {
      setState(IDLE)
      copilot.removePage()
    },
  }
}

export type Hands = ReturnType<typeof useHands>

const mark = (on: OpenedPage, items: readonly HandItem[]) =>
  toHands(on.tabId, { do: 'mark', marks: items.map(({ tag, element }) => ({ n: element.n, tag })) })

/** The tab in front of the person, at the same address. */
async function isStillThere(on: OpenedPage): Promise<boolean> {
  const tab = await chrome.tabs.get(on.tabId).catch(() => undefined)
  return tab?.active === true && tab.url === on.address
}

/** The settings read again: what an administrator has just cut is obeyed. */
async function whyNot(orgId: string, on: OpenedPage): Promise<string | null> {
  try {
    const now = await getSetup(orgId)
    if (now.access === 'off') return messageFor('copilot_off')
    if (!now.may_act) return messageFor('copilot_actions_off')
    if (isForbidden(on.site, [...now.forbidden_sites, ...(await ownSites())])) {
      return messageFor('copilot_site_forbidden')
    }
    return isActionSite(on.site, now.action_sites) ? null : messageFor('copilot_site_not_listed')
  } catch (error) {
    return errorMessage(error)
  }
}

const isChange = ({ kind }: HandItem) => kind !== 'click' && kind !== 'scroll'
const isMade = ({ state }: HandItem) => state === 'done' || state === 'uncertain'

function counted(
  items: readonly HandItem[],
  ending: CopilotActed['ending'],
  model_id: string,
): CopilotActed {
  const count = (test: (item: HandItem) => boolean) => items.filter(test).length
  const done = (...kinds: PageAction[]) =>
    count((one) => one.state === 'done' && kinds.includes(one.kind))
  return {
    filled: done('fill'),
    chosen: done('choose'),
    checked: done('check', 'uncheck'),
    clicked: done('click'),
    confirmed: count((one) => one.engaging && one.kind === 'click' && isMade(one)),
    refused: count((one) => one.state === 'refused' || one.state === 'declined'),
    uncertain: count((one) => one.state === 'uncertain'),
    undone: false,
    ending,
    model_id,
  }
}
