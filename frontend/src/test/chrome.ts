/** A fake of the parts of Chrome that the copilot uses (spec 042), and the page in its tab. */
import { vi } from 'vitest'
import { type Answers, type Order, type SeenElement, hands } from '../extension/hands'
import type { PageSigns, ReadText } from '../extension/readPage'
import { inspectPage, readPage } from '../extension/readPage'

type Changes = Record<string, { newValue?: unknown }>

function area(name: string, listeners: Set<(changes: Changes, area: string) => void>) {
  const kept = new Map<string, unknown>()
  const tell = (changes: Changes) => listeners.forEach((listener) => listener(changes, name))
  return {
    kept,
    get: vi.fn(async (key: string) => (kept.has(key) ? { [key]: structuredClone(kept.get(key)) } : {})),
    set: vi.fn(async (items: Record<string, unknown>) => {
      for (const [key, value] of Object.entries(items)) kept.set(key, structuredClone(value))
      tell(Object.fromEntries(Object.entries(items).map(([key, newValue]) => [key, { newValue }])))
    }),
    remove: vi.fn(async (key: string) => {
      if (kept.delete(key)) tell({ [key]: {} })
    }),
    setAccessLevel: vi.fn(async () => undefined),
  }
}

export interface FakeTab {
  url: string
  signs?: Partial<PageSigns>
  read?: Partial<ReadText> | null
  /** Chrome refuses the script. */
  closed?: boolean
  active?: boolean
  /** What `hands` finds there (spec 043). */
  elements?: SeenElement[]
  /** What it answers to an order; else, what it says when all goes well. */
  answers?: (order: Order) => unknown
}

const WELL: { [K in keyof Answers]: Answers[K] } = {
  look: [],
  mark: true,
  start: true,
  act: 'done',
  form: { to: null, fields: [], more: 0, hidden: 0 },
  said: [],
  undo: { restored: 1, kept: 0 },
  forget: true,
}

export const PAGE_TEXT = 'Le plafond des achats sans devis est de 800 euros par commande.'

export function fakeChrome(tabs: Record<number, FakeTab> = {}) {
  const storageListeners = new Set<(changes: Changes, area: string) => void>()
  const local = area('local', storageListeners)
  const session = area('session', storageListeners)
  const clicked: ((tab: { id?: number; windowId: number }) => void)[] = []
  const messages: chrome.ExternalListener[] = []
  /** The functions run in a tab, in order: `inspect 1`, `read 1`. */
  const ran: string[] = []
  /** The orders given to `hands`, in order. */
  const orders: Order[] = []
  /** The sites that the person allowed. */
  const granted = new Set<string>()
  const executeScript = vi.fn(async (injection: { target: { tabId: number }; func: unknown; args?: unknown[] }) => {
    const { target, func, args } = injection
    const tab = tabs[target.tabId]
    if (tab === undefined || tab.closed) throw new Error('Cannot access this page.')
    if (func === inspectPage) {
      ran.push(`inspect ${target.tabId}`)
      return [{ result: { password: false, card: false, ...tab.signs } }]
    }
    if (func === hands) {
      const order = structuredClone(args?.[0]) as Order
      orders.push(order)
      const answer = tab.answers?.(order)
      if (answer !== undefined) return [{ result: await answer }]
      return [{ result: order.do === 'look' ? (tab.elements ?? []) : WELL[order.do] }]
    }
    if (func !== readPage) throw new Error('Unknown function.')
    ran.push(`read ${target.tabId}`)
    if (tab.read === null) return [{ result: null }]
    return [{ result: { title: 'Guide des achats', text: PAGE_TEXT, selected: false, cut: false, ...tab.read } }]
  })
  const fake = {
    action: { onClicked: { addListener: (f: (typeof clicked)[number]) => clicked.push(f) } },
    sidePanel: { open: vi.fn(async () => undefined) },
    tabs: {
      get: vi.fn(async (id: number) => {
        if (tabs[id] === undefined) throw new Error('No tab.')
        return { id, windowId: 1, url: tabs[id].url, active: tabs[id].active ?? true }
      }),
    },
    scripting: { executeScript },
    permissions: {
      request: vi.fn(async ({ origins }: { origins: string[] }) => {
        origins.forEach((origin) => granted.add(origin))
        return true
      }),
      remove: vi.fn(async ({ origins }: { origins: string[] }) => {
        origins.forEach((origin) => granted.delete(origin))
        return true
      }),
      getAll: vi.fn(async () => ({ origins: ['http://localhost:5173/*', ...granted] })),
    },
    storage: {
      local,
      session,
      onChanged: {
        addListener: (f: (changes: Changes, area: string) => void) => storageListeners.add(f),
        removeListener: (f: (changes: Changes, area: string) => void) => storageListeners.delete(f),
      },
    },
    runtime: {
      onMessageExternal: { addListener: (f: chrome.ExternalListener) => messages.push(f) },
      sendMessage: vi.fn(),
    },
  }
  vi.stubGlobal('chrome', fake)
  return {
    ...fake,
    local,
    session,
    tabs,
    ran,
    orders,
    executeScript,
    /** The gesture: the icon, or the shortcut, which is the same event. */
    click: (tabId: number) => clicked.forEach((f) => f({ id: tabId, windowId: 1 })),
    /** What a page of `origin` gets; undefined: nobody listens. */
    say: (origin: string | undefined, message: unknown) =>
      new Promise<unknown>((resolve) => {
        const isAwaited = messages.map((f) => f(message, { origin }, resolve)).some(Boolean)
        if (!isAwaited) resolve(undefined)
      }),
  }
}

export type FakeChrome = ReturnType<typeof fakeChrome>
