/**
 * What the pages of Forge say to the extension of this browser (spec 042, plan P1). Only the origin
 * of Forge is listened to (`src/extension/background.ts`), and a page can only write to an extension
 * whose identifier it knows: this one, fixed by the public key of the manifest.
 */
export const EXTENSION_ID = 'kmecciaeemiciiaeojaeikmaghigeeck'

export type ToExtension =
  | { type: 'forge.copilot.challenge' }
  | { type: 'forge.copilot.code'; code: string }

/** Its answer; null: no extension here, or it did not answer. */
function ask(message: ToExtension): Promise<Record<string, unknown> | null> {
  return new Promise((resolve) => {
    const runtime = typeof chrome === 'undefined' ? undefined : chrome.runtime
    if (runtime?.sendMessage === undefined) return resolve(null)
    try {
      runtime.sendMessage(EXTENSION_ID, message, (answer) => {
        // Read, or Chrome writes it in the console: nobody at this identifier.
        const isAbsent = runtime.lastError !== undefined
        const isAnswer = typeof answer === 'object' && answer !== null
        resolve(isAbsent || !isAnswer ? null : (answer as Record<string, unknown>))
      })
    } catch {
      resolve(null)
    }
  })
}

/** The challenge (S256) of a new link, whose secret stays in the extension; null: no extension. */
export async function askChallenge(): Promise<string | null> {
  const answer = await ask({ type: 'forge.copilot.challenge' })
  return typeof answer?.challenge === 'string' ? answer.challenge : null
}

/** Hands the code over; whether the browser is linked now. */
export async function giveCode(code: string): Promise<boolean> {
  const answer = await ask({ type: 'forge.copilot.code', code })
  return answer?.linked === true
}
