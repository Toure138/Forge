/**
 * The service worker of the copilot (spec 042, plan P1 and P8): it opens the panel at the gesture,
 * and links this browser to the person signed in to Forge. It reads no page.
 */
import { claimLink } from './copilotApi'
import { FORGE_ORIGIN } from './origin'
import { GESTURE, LINK } from './storageKeys'

/** The secret of a link that begins, in memory for the two minutes of its code. */
const SECRET = 'secret'
const SECRET_MS = 120_000

function base64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes))
    .replaceAll('+', '-')
    .replaceAll('/', '_')
    .replace(/=+$/, '')
}

async function newChallenge(): Promise<string> {
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)))
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  await chrome.storage.session.set({ [SECRET]: { verifier, until: Date.now() + SECRET_MS } })
  return base64url(new Uint8Array(digest))
}

/** The secret is used once, whatever comes of it. */
async function link(code: string): Promise<boolean> {
  const { [SECRET]: kept } = await chrome.storage.session.get(SECRET)
  await chrome.storage.session.remove(SECRET)
  if (typeof kept !== 'object' || kept === null) return false
  const { verifier, until } = kept as { verifier: string; until: number }
  if (Date.now() > until) return false
  const token = await claimLink(code, verifier)
  await chrome.storage.local.set({ [LINK]: token })
  return true
}

function onMessage(message: unknown, sender: { origin?: string }, reply: (answer: unknown) => void) {
  // The manifest says it already; checked again here, exactly.
  if (sender.origin !== FORGE_ORIGIN) return false
  if (typeof message !== 'object' || message === null || !('type' in message)) return false
  if (message.type === 'forge.copilot.challenge') {
    void newChallenge().then(
      (challenge) => reply({ challenge }),
      () => reply(null),
    )
    return true // the answer comes later
  }
  if (message.type === 'forge.copilot.code' && 'code' in message && typeof message.code === 'string') {
    void link(message.code).then(
      (linked) => reply({ linked }),
      () => reply({ linked: false }),
    )
    return true
  }
  return false
}

export function start(): void {
  // A script sent into a page must not read it: it would hold the link.
  void chrome.storage.local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' })
  chrome.action.onClicked.addListener((tab) => {
    if (tab.id === undefined) return
    // During the gesture, or Chrome refuses. The panel gets the number of the tab, nothing else.
    void chrome.sidePanel.open({ windowId: tab.windowId })
    void chrome.storage.session.set({ [GESTURE]: { tabId: tab.id, at: Date.now() } })
  })
  chrome.runtime.onMessageExternal.addListener(onMessage)
}
