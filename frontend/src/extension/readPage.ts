/**
 * The two functions that run IN the page that the person gives (spec 042, FR-5, FR-8). Each is sent
 * alone by `chrome.scripting`: it can use nothing of this file, not even the other one. They read;
 * they change nothing.
 */

export interface PageSigns {
  password: boolean
  card: boolean
}

export interface ReadText {
  title: string
  text: string
  /** Only what the person selected. */
  selected: boolean
  /** There was more than `limit`. */
  cut: boolean
}

/** Whether the page holds a field for a password or a bank card: yes or no, and no text. */
export function inspectPage(): PageSigns {
  const signs = { password: false, card: false }
  const card =
    /card.?(num|no\b|holder|expir|cvc|cvv|code)|cc.?(num|exp|csc|cvc|cvv)|\bcvv|\bcvc|security.?code|(num|n)[eé]?ro.?(de.?)?carte|carte.?bancaire/i
  const paying =
    /(^|\.)(stripe\.com|stripe\.network|adyen\.com|braintreegateway\.com|braintree-api\.com|checkout\.com|worldpay\.com|payplug\.com|mollie\.com|squarecdn\.com|squareup\.com|paypal\.com|cybersource\.com|globalpay\.com|spreedly\.com|payline\.com|systempay\.fr|sogenactif\.com)$/
  const rootOf = (element: Element): ShadowRoot | null => {
    // Chrome gives a script of an extension the closed ones too.
    const dom = (globalThis as { chrome?: { dom?: { openOrClosedShadowRoot?: unknown } } }).chrome?.dom
    const open = dom?.openOrClosedShadowRoot
    try {
      return typeof open === 'function' ? open(element) : element.shadowRoot
    } catch {
      return element.shadowRoot
    }
  }
  const look = (root: Document | ShadowRoot) => {
    for (const element of root.querySelectorAll('*')) {
      if (element instanceof HTMLInputElement) {
        const told = element.autocomplete.toLowerCase()
        if (element.type === 'password' || told.includes('password')) signs.password = true
        const names = [element.name, element.id, element.placeholder]
        names.push(element.getAttribute('aria-label') ?? '')
        if (/(^|\s)cc-/.test(told) || names.some((name) => card.test(name))) signs.card = true
      } else if (element instanceof HTMLIFrameElement && element.src !== '') {
        const host = URL.canParse(element.src) ? new URL(element.src).hostname : ''
        if (paying.test(host)) signs.card = true
      }
      const inside = rootOf(element)
      if (inside !== null) look(inside)
    }
  }
  look(document)
  return signs
}

/**
 * The text that is seen, or only what is selected, read until it goes past `limit` characters. Never what is typed in a form, nor what is hidden. Null: the tab has gone to
 * another page since `address`.
 */
export function readPage(address: string, limit: number): ReadText | null {
  if (location.href !== address) return null
  const skipped = new Set(
    ('SCRIPT STYLE NOSCRIPT TEMPLATE INPUT TEXTAREA SELECT DATALIST IFRAME FRAME OBJECT EMBED CANVAS' +
      ' AUDIO VIDEO svg HEAD').split(' '),
  )
  const selection = getSelection()
  const range =
    selection !== null && !selection.isCollapsed && selection.rangeCount > 0
      ? selection.getRangeAt(0)
      : null
  let text = ''

  const add = (piece: string) => {
    if (text.length <= limit) text += piece
  }
  const newLine = () => {
    if (text !== '' && !text.endsWith('\n')) add('\n')
  }
  const isGone = (element: Element, style: CSSStyleDeclaration): boolean => {
    if (style.display === 'none' || style.opacity === '0' || style.fontSize === '0px') return true
    if (style.contentVisibility === 'hidden') return true
    if (style.display === 'contents') return false
    if (typeof element.checkVisibility === 'function' && !element.checkVisibility()) return true
    const box = element.getBoundingClientRect()
    if (style.overflow !== 'visible' && (box.width <= 1 || box.height <= 1)) return true
    // Put out of the page, to the left or above.
    const isPlaced = style.position === 'absolute' || style.position === 'fixed'
    return isPlaced && box.width > 0 && (box.right + scrollX <= 0 || box.bottom + scrollY <= 0)
  }
  const words = (node: Text, style: CSSStyleDeclaration) => {
    if (style.visibility !== 'visible') return
    let value = node.data
    if (range !== null) {
      if (!range.intersectsNode(node)) return
      const end = node === range.endContainer ? range.endOffset : value.length
      value = value.slice(node === range.startContainer ? range.startOffset : 0, end)
    }
    if (!style.whiteSpace.startsWith('pre')) {
      value = value.replace(/\s+/g, ' ')
      if (text === '' || /\s$/.test(text)) value = value.trimStart()
    }
    add(value)
  }
  const walk = (nodes: Iterable<Node>, style: CSSStyleDeclaration) => {
    for (const node of nodes) {
      if (text.length > limit) return
      if (node instanceof Text) words(node, style)
      else if (node instanceof Element) enter(node)
    }
  }
  const enter = (element: Element) => {
    if (element.tagName === 'BR') return newLine()
    if (skipped.has(element.tagName)) return
    const editable = element.getAttribute('contenteditable')
    if (editable !== null && editable !== 'false') return
    if (element instanceof HTMLElement && element.isContentEditable) return
    if (/^(textbox|searchbox|combobox)$/.test(element.getAttribute('role') ?? '')) return
    const style = getComputedStyle(element)
    if (isGone(element, style)) return
    const isCell = style.display === 'table-cell'
    const isBlock = !isCell && !/^(inline|contents|ruby)/.test(style.display)
    if (isBlock) newLine()
    const inside = element.shadowRoot
    const given = element instanceof HTMLSlotElement ? element.assignedNodes({ flatten: true }) : []
    const isClosed = element instanceof HTMLDetailsElement && !element.open
    if (isClosed) {
      const summary = [...element.children].find((child) => child.tagName === 'SUMMARY')
      if (summary !== undefined) enter(summary)
    } else {
      walk(inside?.childNodes ?? (given.length > 0 ? given : element.childNodes), style)
    }
    if (isBlock) newLine()
    else if (isCell && element.nextElementSibling !== null) add('\t')
  }

  if (document.body !== null) enter(document.body)
  const cut = text.length > limit
  text = text.slice(0, limit).replace(/[ \t]+\n/g, '\n').trim()
  return { title: document.title, text, selected: range !== null, cut }
}
