/**
 * From the gesture of the person to the text of the page (spec 042, FR-2 to FR-8). Everything that
 * can refuse comes before any reading, in this order: the address, the settings read again, the
 * forbidden sites, then two questions to the page that answer yes or no.
 *
 * Chrome lets the extension read the tab until it goes to another SITE (T001): it reads once, here,
 * and never again without a new gesture.
 */
import { type Answers, type Order, type SeenElement, hands } from './hands'
import { type PageSigns, type ReadText, inspectPage, readPage } from './readPage'
import { isForbidden, siteOf } from './siteLevels'

export const MAX_TEXT = 60_000
const MAX_TITLE = 300
/** Under it, a page has nothing to ask about. A selection may be short. */
const MIN_TEXT = 40
/** What the server takes for a site (`PageSite`). */
const SITE = /^[a-z0-9-]+(\.[a-z0-9-]+)*(:\d{1,5})?$/

export type Refusal =
  | 'browser_page'
  | 'local_file'
  | 'not_secure'
  | 'copilot_site_forbidden'
  | 'password'
  | 'card'
  | 'changed'
  | 'empty'

export interface OpenedPage {
  site: string
  title: string
  /** Exactly what leaves with a question, and what « Voir ce qui part » shows. */
  text: string
  cut: boolean
  selected: boolean
  /** Where it was read, to act there and nowhere else: neither ever leaves (spec 043). */
  tabId: number
  address: string
  /** Null: the copilot may not act on this site. */
  elements: SeenElement[] | null
}

export type PageResult = OpenedPage | { refusal: Refusal }

function refusalOf(address: string | undefined): Refusal | null {
  if (address === undefined || !URL.canParse(address)) return 'browser_page'
  const { protocol, hostname } = new URL(address)
  if (protocol === 'file:') return 'local_file'
  if (protocol !== 'https:' && protocol !== 'http:') return 'browser_page'
  const isHere = /^(127\.0\.0\.1|(.+\.)?localhost)$/.test(hostname)
  if (protocol === 'http:' && !isHere) return 'not_secure'
  return SITE.test(siteOf(address)) ? null : 'browser_page'
}

async function inTab<A extends unknown[], R>(
  tabId: number,
  func: (...args: A) => R,
  args: A,
): Promise<Awaited<R> | undefined> {
  // The main frame only: the pages of others inside it are not read.
  const [frame] = await chrome.scripting.executeScript({ target: { tabId }, func, args })
  return frame?.result
}

export const MAX_ELEMENTS = 150

/** One order to the page (`hands.ts`); undefined: the page has gone. */
export async function toHands<O extends Order>(
  tabId: number,
  order: O,
): Promise<Answers[O['do']] | undefined> {
  const answer = await inTab(tabId, hands, [order]).catch(() => undefined)
  return answer as Answers[O['do']] | undefined
}

/** The same rule as `copilot_sites.may_act_on` of the server: the site itself, with its port. */
export function isActionSite(site: string, sites: readonly string[]): boolean {
  return sites.includes(site.toLowerCase().replace(/^www\./, ''))
}

/** `settings` reads them again: it may throw (link cut, copilot off), before any reading. */
export async function openPage(
  tabId: number,
  settings: () => Promise<{ forbidden: readonly string[]; actionSites: readonly string[] }>,
): Promise<PageResult> {
  const tab = await chrome.tabs.get(tabId).catch(() => undefined)
  const address = tab?.url
  const refusal = refusalOf(address)
  if (refusal !== null || address === undefined) return { refusal: refusal ?? 'browser_page' }
  const site = siteOf(address)
  const { forbidden, actionSites } = await settings()
  if (isForbidden(site, forbidden)) return { refusal: 'copilot_site_forbidden' }

  let signs: PageSigns | undefined
  let read: ReadText | null | undefined
  try {
    signs = await inTab(tabId, inspectPage, [])
    if (signs === undefined) return { refusal: 'browser_page' }
    if (signs.password) return { refusal: 'password' }
    if (signs.card) return { refusal: 'card' }
    read = await inTab(tabId, readPage, [address, MAX_TEXT])
  } catch {
    // A page that Chrome keeps for itself (its store), or a tab that has gone.
    return { refusal: 'browser_page' }
  }
  if (read === null || read === undefined) return { refusal: 'changed' }
  const { selected, cut, text } = read
  if (text.length < (selected ? 1 : MIN_TEXT)) return { refusal: 'empty' }
  const title = read.title.trim().slice(0, MAX_TITLE)
  const look: Order = { do: 'look', address, most: MAX_ELEMENTS }
  const elements = isActionSite(site, actionSites) ? await toHands(tabId, look) : null
  return { site, title, text, cut, selected, tabId, address, elements: elements ?? null }
}
