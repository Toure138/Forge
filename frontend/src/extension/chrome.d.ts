/**
 * The only parts of the Chrome API that the copilot uses, written by hand (spec 042, plan): another
 * one cannot be called without a line here, where it is seen.
 */
declare namespace chrome {
  interface Listeners<F> {
    addListener(listener: F): void
    removeListener(listener: F): void
  }
  interface Tab {
    id?: number
    windowId: number
    /** Only of the tab that the person gave (`activeTab`). */
    url?: string
    active?: boolean
  }
  interface Area {
    get(key: string): Promise<Record<string, unknown>>
    set(items: Record<string, unknown>): Promise<void>
    remove(key: string): Promise<void>
    setAccessLevel(options: { accessLevel: 'TRUSTED_CONTEXTS' }): Promise<void>
  }
  type Changes = Record<string, { newValue?: unknown }>
  type ExternalListener = (
    message: unknown,
    sender: { origin?: string },
    reply: (answer: unknown) => void,
  ) => boolean

  const action: { onClicked: Listeners<(tab: Tab) => void> }
  const sidePanel: { open(options: { windowId: number }): Promise<void> }
  const tabs: { get(tabId: number): Promise<Tab> }
  const scripting: {
    /** A promise of the function is awaited. */
    executeScript<A extends unknown[], R>(injection: {
      target: { tabId: number }
      func: (...args: A) => R
      args?: A
    }): Promise<{ result?: Awaited<R> }[]>
  }
  /** The sites where the person lets the copilot act (spec 043). */
  const permissions: {
    request(asked: { origins: string[] }): Promise<boolean>
    remove(given: { origins: string[] }): Promise<boolean>
    getAll(): Promise<{ origins?: string[] }>
  }
  const storage: {
    /** On this computer, until the extension is removed. Never a text of a page. */
    local: Area
    /** In memory, until the browser is closed. */
    session: Area
    onChanged: Listeners<(changes: Changes, area: string) => void>
  }
  const runtime: {
    lastError?: { message?: string }
    onMessageExternal: Listeners<ExternalListener>
    sendMessage(extensionId: string, message: unknown, reply: (answer: unknown) => void): void
  }
}
