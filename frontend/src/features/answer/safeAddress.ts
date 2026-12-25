import { UNSEEN } from './invisible'

/** An address that may be opened, once its confirmation is given (FR-7, FR-8). */
export interface SafeAddress {
  /** As written: the one to show, to copy and to open. */
  address: string
  /** The name of the site, as written in `address`. */
  site: string
  /** The same name without ambiguity (`xn--…`): it differs from `site` when that one can mislead. */
  hostname: string
}

export type AddressWarning =
  /** The text of the link looks like another address. */
  | 'other-address'
  /** The name of the site may imitate another one: `hostname` is shown too. */
  | 'ambiguous-name'
  /** Something follows the name of the page (`?…` or `#…`), and the site can read it. */
  | 'extra-information'
  /** `http://`. */
  | 'not-encrypted'

const HAS_UNSEEN = new RegExp(`[${UNSEEN}]`, 'u')

/** The site and its port. Written in full: the browser would also accept `https:site.example`. */
const AUTHORITY = /^https?:\/\/([^/?#]+)/i

/**
 * The address, if it may become a link: complete, in `https://` or `http://`. Anything else stays
 * text (`undefined`): another protocol, a user name (which looks like the site), an invisible
 * character, a name written in codes. The address comes from a model: never open one that has not
 * passed here.
 */
export function safeAddress(written: string): SafeAddress | undefined {
  // A browser reads `\` as `/`, and drops some invisible characters: what is read would not be
  // what is opened.
  if (HAS_UNSEEN.test(written) || written.includes('\\')) return undefined
  const authority = AUTHORITY.exec(written)?.[1]
  if (authority === undefined || /[@%]/.test(authority)) return undefined
  const url = parse(written)
  if (url === undefined) return undefined
  return { address: written, site: authority.replace(/:\d*$/, ''), hostname: url.hostname }
}

/** What to say before a link is opened (FR-8), the most misleading first. */
export function addressWarnings(safe: SafeAddress, linkText: string): AddressWarning[] {
  const url = new URL(safe.address)
  const warnings: AddressWarning[] = []
  if (linkText !== safe.address && looksLikeAnother(linkText, url)) warnings.push('other-address')
  if (safe.hostname !== safe.site.toLowerCase() || /(?:^|\.)xn--/.test(safe.hostname)) {
    warnings.push('ambiguous-name')
  }
  if (url.search !== '' || url.hash !== '') warnings.push('extra-information')
  if (url.protocol === 'http:') warnings.push('not-encrypted')
  return warnings
}

/** Whatever an address is not made of. */
const BETWEEN_WORDS = /[^\p{L}\p{N}\p{M}\-._~:/?#@&=+%]+/u
const WITHOUT_WIDTH = /[\p{Cf}\p{Default_Ignorable_Code_Point}]/gu
const PROTOCOL = /^(?:https?:|[a-z][a-z\d+.-]*:(?=\/\/))\/*/i

/**
 * Whether a word of `text` looks like an address that is not `url`. In doubt, it does (« Node.js »):
 * a warning too many costs less than a site taken for another.
 */
function looksLikeAnother(text: string, url: URL): boolean {
  const readable = text.normalize('NFKC').replace(WITHOUT_WIDTH, '').replaceAll('\\', '/')
  return readable.split(BETWEEN_WORDS).some((word) => {
    const written = withoutFinalPoints(word)
    const protocol = PROTOCOL.exec(written)?.[0] ?? ''
    const [authority, page] = splitAt(written.slice(protocol.length), /[/?#]/)
    const [site] = splitAt(authority.slice(authority.lastIndexOf('@') + 1), /:/)
    if (protocol === '' && !looksLikeSite(site)) return false
    if (site === '') return false
    const shown = parse(`https://${site}${page}`)
    if (shown === undefined || withoutWww(shown) !== withoutWww(url)) return true
    return page !== '' && page !== '/' && pageOf(shown) !== pageOf(url)
  })
}

/** `name.example`: at least two parts, the last one in letters (unlike « 1.2 »). */
function looksLikeSite(name: string): boolean {
  const parts = name.split('.')
  return (
    parts.length > 1 &&
    parts.every((part) => /^[\p{L}\p{N}\p{M}-]+$/u.test(part)) &&
    /^(?:xn--.+|\p{L}[\p{L}\p{M}]+)$/iu.test(parts[parts.length - 1])
  )
}

function parse(address: string): URL | undefined {
  try {
    return new URL(address)
  } catch {
    return undefined
  }
}

function withoutWww(url: URL): string {
  return url.hostname.replace(/^www\./, '')
}

function pageOf(url: URL): string {
  return url.pathname.replace(/\/$/, '') + url.search + url.hash
}

/** The two parts of `text`, the second one from the first `separator`. */
function splitAt(text: string, separator: RegExp): [string, string] {
  const at = text.search(separator)
  return at === -1 ? [text, ''] : [text.slice(0, at), text.slice(at)]
}

/** The points that end a sentence, not an address. */
function withoutFinalPoints(word: string): string {
  let end = word.length
  while (end > 0 && '.:?'.includes(word[end - 1])) end--
  return word.slice(0, end)
}
