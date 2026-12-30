/**
 * The one function that sees the elements of a page and acts on them (spec 043, plan P1 and P5;
 * ADR-0036). It is sent alone by `chrome.scripting`: it can use nothing of this file. What it keeps
 * lives in the isolated world of the extension, which the page cannot read.
 *
 * It decides of nothing: `rules.ts` and the person do. But it does a gesture only on the very
 * element that was shown, unchanged, seen in the middle of the screen, and says what it reads after.
 */

export type ElementKind = 'text' | 'long_text' | 'number' | 'date' | 'choice' | 'check' | 'button'

/** What tells about an element, for the rules only: it never leaves the browser. */
export interface ElementSigns {
  type: string
  autocomplete: string
  /** Every other text that names it: its accessible name, title, `name`, `id`, image… */
  names: string
  shape: 'tab' | 'fold' | 'sort' | null
  /** Sends a form. */
  sends: boolean
  /** Goes to another page. */
  leads: boolean
  /** To another site, or out of the browser. */
  away: boolean
  downloads: boolean
  /** The page wrote what a change does. */
  reacts: boolean
}

export interface SeenElement {
  n: number
  kind: ElementKind
  label: string
  options: string[]
  filled: boolean
  /** What is in it now: for the panel, never sent. Empty for a password. */
  value: string
  signs: ElementSigns
}

export interface FormField {
  label: string
  value: string
  kind: ElementKind
  signs: ElementSigns
}
export interface FormSeen {
  /** Where it goes, when it is another site. */
  to: string | null
  fields: FormField[]
  /** Filled fields beyond those. */
  more: number
  hidden: number
}

export type Done = 'done' | 'refused' | 'uncertain' | 'changed' | 'unseen' | 'interrupted'

export type Order =
  | { do: 'look'; address: string; most: number }
  | { do: 'mark'; marks: { n: number; tag: string }[] }
  | { do: 'start' }
  | { do: 'act'; n: number; kind: string; value: string }
  | { do: 'form'; n: number }
  | { do: 'said' }
  | { do: 'undo' }
  | { do: 'forget' }

export interface Answers {
  look: SeenElement[] | null
  mark: boolean
  start: boolean
  act: Done
  form: FormSeen | null
  said: string[]
  undo: { restored: number; kept: number }
  forget: boolean
}

export function hands(order: Order): unknown {
  type Item = {
    element: HTMLElement
    seen: SeenElement
    parent: ParentNode | null
    /** What is in it, as far as this knows. */
    now: string
    /** Of a radio: the one of its group that was chosen. */
    before: HTMLInputElement | null
  }
  type Written = { item: Item; value: string }
  type State = {
    address: string
    items: Map<number, Item>
    written: Written[]
    said: Set<string>
    interrupted: boolean
    overlay: HTMLElement | null
    stop: (() => void)[]
  }
  const world = globalThis as { __forgeHands?: State }

  // --- what an element is ---

  const clean = (text: string | null | undefined, most = 200) =>
    (text ?? '').replace(/\s+/g, ' ').trim().slice(0, most)
  const shownText = (element: Element | null | undefined) =>
    element === null || element === undefined
      ? ''
      : clean((element as HTMLElement).innerText ?? element.textContent)
  const roleOf = (element: Element) => (element.getAttribute('role') ?? '').toLowerCase().split(' ')[0]

  const kindOf = (element: HTMLElement): ElementKind | null => {
    if (element instanceof HTMLTextAreaElement) return element.readOnly ? null : 'long_text'
    if (element instanceof HTMLSelectElement) return element.multiple ? null : 'choice'
    if (element instanceof HTMLInputElement) {
      const { type } = element
      if (/^(submit|button|image|reset|file)$/.test(type)) return 'button'
      if (type === 'checkbox' || type === 'radio') return 'check'
      if (element.readOnly) return null
      if (type === 'number') return 'number'
      if (type === 'date') return 'date'
      return /^(text|search|tel|url|email|password)$/.test(type) ? 'text' : null
    }
    // A text already there may have a shape that writing would lose.
    if (element.isContentEditable) {
      const isTop = !(element.parentElement?.isContentEditable ?? false)
      return isTop && shownText(element) === '' ? 'long_text' : null
    }
    if (element instanceof HTMLButtonElement || element.tagName === 'SUMMARY') return 'button'
    if (element instanceof HTMLAnchorElement) return element.hasAttribute('href') ? 'button' : null
    if (/^(button|link|tab|switch|checkbox|radio|menuitem)$/.test(roleOf(element))) return 'button'
    return element.tagName === 'TH' && element.hasAttribute('aria-sort') ? 'button' : null
  }

  const named = (element: HTMLElement, attribute: string) =>
    (element.getAttribute(attribute) ?? '')
      .split(/\s+/)
      .filter((id) => id !== '')
      .map((id) => shownText((element.getRootNode() as Document | ShadowRoot).getElementById(id)))
      .join(' ')

  /** The text that the person sees first; another one only without it. */
  const labelOf = (element: HTMLElement, kind: ElementKind): string => {
    const own = kind === 'button' ? shownText(element) : ''
    const input = element instanceof HTMLInputElement ? element : null
    const typed = kind === 'button' && input !== null && input.type !== 'file' ? clean(input.value) : ''
    const labels = 'labels' in element ? (element.labels as NodeListOf<HTMLLabelElement> | null) : null
    // The options of a list inside its label are not its name.
    const withoutFields = (label: HTMLElement) =>
      [...label.querySelectorAll<HTMLElement>('select, textarea')].reduce(
        (text, field) => clean(text.replace(shownText(field), ' ')),
        shownText(label),
      )
    const told = clean([...(labels ?? [])].map(withoutFields).join(' '))
    const group = kind === 'check' ? shownText(element.closest('fieldset')?.querySelector('legend')) : ''
    const image = element.querySelector('img[alt], svg title')
    const name =
      own ||
      typed ||
      told ||
      clean(named(element, 'aria-labelledby')) ||
      clean(element.getAttribute('aria-label')) ||
      clean(element.getAttribute('title')) ||
      clean(element.getAttribute('placeholder')) ||
      clean(element.getAttribute('alt')) ||
      clean(image?.getAttribute('alt') ?? image?.textContent) ||
      (kind === 'button' ? '' : shownText(element.closest('td')?.previousElementSibling))
    return clean(group === '' ? name : `${group} : ${name}`)
  }

  const signsOf = (element: HTMLElement): ElementSigns => {
    const input = element instanceof HTMLInputElement ? element : null
    const button = element instanceof HTMLButtonElement ? element : null
    const link = element.closest('a')
    const role = roleOf(element)
    const image = element.querySelector('img[alt], svg title')
    const type = (input?.type ?? button?.type ?? '').toLowerCase()
    const address = link?.getAttribute('href') ?? ''
    const isCode = /^\s*(#|javascript:)/i.test(address)
    const to = link !== null && URL.canParse(link.href) ? new URL(link.href) : null
    return {
      type,
      autocomplete: element.getAttribute('autocomplete') ?? '',
      names: clean(
        [
          shownText(element),
          named(element, 'aria-labelledby'),
          // « Supprime tout » says what a button does; under a field, it is only a help.
          kindOf(element) === 'button' ? named(element, 'aria-describedby') : '',
          ...['aria-label', 'title', 'name', 'id', 'placeholder', 'alt', 'value', 'data-testid', 'data-action'].map(
            (attribute) =>
              // What is typed is not a name.
              attribute === 'value' && !/^(submit|button|reset)?$/.test(type)
                ? ''
                : (element.getAttribute(attribute) ?? ''),
          ),
          image?.getAttribute('alt') ?? image?.textContent ?? '',
        ].join(' '),
        1_000,
      ),
      shape:
        role === 'tab'
          ? 'tab'
          : element.tagName === 'SUMMARY' || element.hasAttribute('aria-expanded')
            ? 'fold'
            : element.closest('th[aria-sort]') !== null
              ? 'sort'
              : null,
      sends: /^(submit|image|reset)$/.test(type) && ((input ?? button)?.form ?? null) !== null,
      leads: link !== null && address !== '' && !isCode,
      away:
        link !== null &&
        address !== '' &&
        !isCode &&
        (to === null || !/^https?:$/.test(to.protocol) || to.host !== location.host),
      downloads: link?.hasAttribute('download') ?? false,
      reacts: ['onchange', 'oninput', 'onclick', 'onblur'].some(
        (name) => element.tagName !== 'BUTTON' && element.hasAttribute(name),
      ),
    }
  }

  const valueOf = (element: HTMLElement): string => {
    if (element instanceof HTMLInputElement) {
      if (element.type === 'checkbox' || element.type === 'radio') return element.checked ? 'on' : ''
      return /^(password|file|submit|button|image|reset)$/.test(element.type) ? '' : element.value
    }
    if (element instanceof HTMLTextAreaElement) return element.value
    if (element instanceof HTMLSelectElement) return clean(element.selectedOptions[0]?.label, 100)
    return element.isContentEditable ? (element.innerText ?? '').replace(/\n$/, '') : ''
  }
  const isEmpty = (element: HTMLElement) =>
    element instanceof HTMLSelectElement ? element.value === '' : valueOf(element) === ''
  const optionsOf = (element: HTMLElement) =>
    element instanceof HTMLSelectElement
      ? [...element.options].filter((o) => !o.disabled).map((o) => clean(o.label, 100)).slice(0, 50)
      : []
  const isOff = (element: HTMLElement) =>
    element.matches(':disabled') ||
    element.getAttribute('aria-disabled') === 'true' ||
    element.closest('[inert]') !== null

  // --- whether it is seen ---

  const parentOf = (element: Element): Element | null => {
    if (element.assignedSlot) return element.assignedSlot
    const root = element.getRootNode()
    return element.parentElement ?? (root instanceof ShadowRoot ? root.host : null)
  }
  const isDrawn = (element: HTMLElement): boolean => {
    if (typeof element.checkVisibility === 'function' && !element.checkVisibility()) return false
    const own = getComputedStyle(element)
    if (own.visibility !== 'visible' || own.display === 'none') return false
    let opacity = 1
    for (let up: Element | null = element; up !== null; up = parentOf(up)) {
      const style = getComputedStyle(up)
      opacity *= style.opacity === '' ? 1 : Number(style.opacity)
      if (style.contentVisibility === 'hidden' && up !== element) return false
    }
    if (opacity < 0.3) return false
    const box = element.getBoundingClientRect()
    if (box.width < 4 || box.height < 4) return false
    return box.right + scrollX > 0 && box.bottom + scrollY > 0
  }
  /** On the screen: nothing is in front of its middle. */
  const isInFront = (element: HTMLElement): boolean => {
    const box = element.getBoundingClientRect()
    const x = box.left + box.width / 2
    const y = box.top + box.height / 2
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return false
    let front = document.elementFromPoint(x, y)
    for (let inside = front?.shadowRoot; inside; inside = front?.shadowRoot) {
      const deeper = inside.elementFromPoint(x, y)
      if (deeper === null || deeper === front) break
      front = deeper
    }
    if (front === null) return false
    if (element.contains(front)) return true
    // The label of a box or of a field, drawn over it, is itself.
    const label = front.closest('label')
    return label !== null && label.control === element
  }
  const isOnScreen = (element: HTMLElement) => {
    const { left, right, top, bottom } = element.getBoundingClientRect()
    return left >= 0 && top >= 0 && right <= innerWidth && bottom <= innerHeight
  }

  // --- the orders ---

  const forget = () => {
    const state = world.__forgeHands
    state?.stop.forEach((end) => end())
    state?.overlay?.remove()
    delete world.__forgeHands
    return true
  }

  const everything = (root: Document | ShadowRoot | Element, found: HTMLElement[]) => {
    for (const element of root.querySelectorAll('*')) {
      if (element instanceof HTMLElement) found.push(element)
      if (element.shadowRoot) everything(element.shadowRoot, found)
    }
    return found
  }

  const look = (address: string, most: number): SeenElement[] | null => {
    forget()
    if (location.href !== address) return null
    const all = everything(document, []).flatMap((element) => {
      const kind = kindOf(element)
      if (kind === null || (kind !== 'button' && isOff(element))) return []
      // Inside a button or a link, the whole one counts.
      if (kind === 'button' && element.parentElement?.closest('button, a[href], summary')) return []
      if (!isDrawn(element) || (isOnScreen(element) && !isInFront(element))) return []
      return [{ element, kind, rank: kind !== 'button' ? 0 : element.closest('a') === null ? 1 : 2 }]
    })
    // Too many: the fields first, then the buttons, then the links; always in the order of the page.
    const kept = new Set([...all].sort((a, b) => a.rank - b.rank).slice(0, most))
    const items = new Map<number, Item>()
    for (const one of all) {
      if (!kept.has(one)) continue
      const { element, kind } = one
      const n = items.size + 1
      const value = valueOf(element)
      const isRadio = element instanceof HTMLInputElement && element.type === 'radio'
      const group = isRadio ? groupOf(element) : []
      items.set(n, {
        element,
        parent: element.parentNode,
        now: value,
        before: group.find((other) => other.checked) ?? null,
        seen: {
          n,
          kind,
          label: labelOf(element, kind),
          options: optionsOf(element),
          filled: !isEmpty(element),
          value,
          signs: signsOf(element),
        },
      })
    }
    world.__forgeHands = {
      address,
      items,
      written: [],
      said: new Set(),
      interrupted: false,
      overlay: null,
      stop: [],
    }
    return [...items.values()].map(({ seen }) => seen)
  }

  const groupOf = (radio: HTMLInputElement) =>
    [...(radio.form ?? document).querySelectorAll('input')].filter(
      (other) => other.type === 'radio' && other.name === radio.name && other.form === radio.form,
    )

  /** Outlined and numbered, in a tree that the page does not get. Never a value (ADR-0036). */
  const mark = (state: State, marks: { n: number; tag: string }[]) => {
    state.overlay?.remove()
    const host = document.createElement('div')
    host.setAttribute('aria-hidden', 'true')
    host.style.cssText =
      'all:initial!important;position:fixed!important;inset:0!important;pointer-events:none!important;z-index:2147483647!important'
    const inside = host.attachShadow({ mode: 'closed' })
    const boxes = marks.flatMap(({ n, tag }) => {
      const element = state.items.get(n)?.element
      if (element === undefined) return []
      const box = document.createElement('div')
      box.style.cssText =
        'position:fixed;box-sizing:border-box;border:3px solid #b45309;border-radius:6px;outline:1px solid #fff'
      // On the right: a label is most often above the start of its field.
      const number = document.createElement('span')
      number.textContent = tag
      number.style.cssText =
        'position:absolute;right:-3px;top:-22px;min-width:20px;height:20px;padding:0 4px;box-sizing:border-box;' +
        'border-radius:6px;background:#b45309;color:#fff;font:700 13px/20px system-ui,sans-serif;text-align:center'
      box.append(number)
      inside.append(box)
      return [{ element, box }]
    })
    const place = () => {
      for (const { element, box } of boxes) {
        const { left, top, width, height } = element.getBoundingClientRect()
        box.style.display = element.isConnected && width > 0 ? 'block' : 'none'
        box.style.left = `${left - 4}px`
        box.style.top = `${top - 4}px`
        box.style.width = `${width + 8}px`
        box.style.height = `${height + 8}px`
      }
    }
    place()
    document.documentElement.append(host)
    state.overlay = host
    addEventListener('scroll', place, { capture: true, passive: true })
    addEventListener('resize', place)
    state.stop.push(() => {
      removeEventListener('scroll', place, { capture: true })
      removeEventListener('resize', place)
    })
    return true
  }

  /** From now on, a key or a click of the person in the page stops everything. */
  const start = (state: State) => {
    const interrupt = (event: Event) => {
      if (event.isTrusted) state.interrupted = true
    }
    for (const type of ['keydown', 'pointerdown']) {
      addEventListener(type, interrupt, { capture: true, passive: true })
      state.stop.push(() => removeEventListener(type, interrupt, { capture: true }))
    }
    state.interrupted = false
    return true
  }

  const isSame = (state: State, { element, seen, parent, now }: Item) =>
    location.href === state.address &&
    element.isConnected &&
    element.parentNode === parent &&
    kindOf(element) === seen.kind &&
    labelOf(element, seen.kind) === seen.label &&
    valueOf(element) === now &&
    JSON.stringify(signsOf(element)) === JSON.stringify(seen.signs)

  const tell = (element: HTMLElement, type: 'input' | 'change') =>
    element.dispatchEvent(
      type === 'input'
        ? new InputEvent('input', { bubbles: true, composed: true })
        : new Event('change', { bubbles: true }),
    )

  /** Writes, without any check. False: there is no such value to give it. */
  const put = (element: HTMLElement, value: string): boolean => {
    if (element instanceof HTMLSelectElement) {
      const option = [...element.options].find((o) => !o.disabled && clean(o.label, 100) === value)
      if (option === undefined) return false
      element.focus({ preventScroll: true })
      element.selectedIndex = option.index
    } else if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) {
      if (element.maxLength >= 0 && value.length > element.maxLength) return false
      element.focus({ preventScroll: true })
      element.value = value
    } else {
      element.focus({ preventScroll: true })
      getSelection()?.selectAllChildren(element)
      // The only way that an editor of rich text hears.
      return document.execCommand(value === '' ? 'delete' : 'insertText', false, value)
    }
    tell(element, 'input')
    tell(element, 'change')
    return true
  }

  const act = async (state: State, n: number, kind: string, value: string): Promise<Done> => {
    const item = state.items.get(n)
    if (item === undefined || !isSame(state, item)) return 'changed'
    const { element, seen } = item
    element.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' })
    await new Promise((resolve) => setTimeout(resolve, 60))
    if (state.interrupted) return 'interrupted'
    if (!isSame(state, item)) return 'changed'
    if (!isDrawn(element) || !isInFront(element)) return 'unseen'
    if (kind === 'scroll') return 'done'
    if (isOff(element)) return 'refused'
    if (kind === 'click') {
      if (seen.kind !== 'button') return 'refused'
      state.said = new Set(announced())
      element.click()
      return 'done'
    }
    let wanted = value
    if (kind === 'check' || kind === 'uncheck') {
      if (seen.kind !== 'check') return 'refused'
      wanted = kind === 'check' ? 'on' : ''
      if (item.now === wanted) return 'done'
      state.written.push({ item, value: wanted })
      element.click()
    } else if (kind === 'fill' || kind === 'choose') {
      if ((seen.kind === 'choice') !== (kind === 'choose')) return 'refused'
      if (seen.kind === 'check' || seen.kind === 'button') return 'refused'
      state.written.push({ item, value: wanted })
      if (!put(element, wanted)) {
        state.written.pop()
        return 'refused'
      }
    } else return 'refused'
    await new Promise((resolve) => setTimeout(resolve, 150))
    // The page may have rewritten it, or put another element in its place.
    if (!element.isConnected) return 'uncertain'
    const now = valueOf(element)
    item.now = now
    if (now === wanted) return 'done'
    return now === seen.value ? 'refused' : 'uncertain'
  }

  /** What the page announces by itself, in the zones made for it. */
  const announced = () =>
    everything(document, [])
      .filter((e) => /^(alert|status|alertdialog)$/.test(roleOf(e)) || e.matches('[aria-live], dialog[open]'))
      .filter(isDrawn)
      .map((e) => clean(shownText(e), 300))
      .filter((text) => text !== '')

  /** What the form of a button holds at this very moment. */
  const form = (state: State, n: number): FormSeen | null => {
    const item = state.items.get(n)
    if (item === undefined || !isSame(state, item)) return null
    const button = item.element as HTMLElement & { form?: HTMLFormElement | null }
    const holder = button.form ?? button.closest('form')
    // Without a form, the page may send whatever it holds.
    // Never `holder.elements`: a field of that name would take its place.
    const all = everything(document, []).filter(
      (e) => holder === null || (e as HTMLInputElement).form === holder || e.closest('form') === holder,
    )
    const fields = all.flatMap((element) => {
      const kind = kindOf(element)
      if (kind === null || kind === 'button' || !isDrawn(element)) return []
      const isSecret = element instanceof HTMLInputElement && element.type === 'password'
      if (isEmpty(element) && !isSecret) return []
      return [{ label: labelOf(element, kind), value: valueOf(element), kind, signs: signsOf(element) }]
    })
    const target = button.getAttribute('formaction') ?? holder?.getAttribute('action') ?? ''
    const to = URL.canParse(target, location.href) ? new URL(target, location.href) : null
    return {
      to:
        to === null || to.origin === location.origin
          ? null
          : to.host === location.host
            ? to.origin // the same site, without its protection
            : to.host || to.protocol,
      fields: fields.slice(0, 60),
      more: Math.max(0, fields.length - 60),
      hidden: all.filter(
        (e) =>
          (e instanceof HTMLInputElement && e.type === 'hidden') ||
          (!isDrawn(e) && !['button', null].includes(kindOf(e)) && !isEmpty(e)),
      ).length,
    }
  }

  /** Each value of before, the last one first; one that was changed since is left alone. */
  const undo = (state: State) => {
    const counts = { restored: 0, kept: 0 }
    for (const { item, value } of state.written.splice(0).reverse()) {
      const { element, before, seen } = item
      if (location.href !== state.address || !element.isConnected || valueOf(element) !== value) {
        counts.kept += 1
        continue
      }
      if (element instanceof HTMLInputElement && seen.kind === 'check') {
        if (element.type === 'radio' && before !== null) before.click()
        else if (element.type === 'radio') {
          element.checked = false
          tell(element, 'change')
        } else element.click()
      } else put(element, seen.value)
      if (valueOf(element) === seen.value) counts.restored += 1
      else counts.kept += 1
    }
    return counts
  }

  if (order.do === 'look') return look(order.address, order.most)
  if (order.do === 'forget') return forget()
  const state = world.__forgeHands
  if (state === undefined) return order.do === 'act' ? 'changed' : null
  switch (order.do) {
    case 'mark':
      return mark(state, order.marks)
    case 'start':
      return start(state)
    case 'act':
      return act(state, order.n, order.kind, order.value)
    case 'form':
      return form(state, order.n)
    case 'said':
      return announced().filter((text) => !state.said.has(text)).slice(0, 5)
    case 'undo':
      return undo(state)
  }
}
