/** A real Chrome without a window, for `runReadPage.mjs` and `runHands.mjs`: nothing is loaded from
 * anywhere, and its profile goes with it. */
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'

const BROWSERS = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
]

export async function withChrome(work) {
  const path = BROWSERS.find((candidate) => existsSync(candidate))
  if (path === undefined) throw new Error('No Chrome nor Edge found.')
  const profile = mkdtempSync(join(tmpdir(), 'forge-read-'))
  const browser = spawn(
    path,
    [
      '--headless=new',
      '--remote-debugging-pipe',
      `--user-data-dir=${profile}`,
      '--no-first-run',
      '--disable-extensions',
      '--disable-background-networking',
      '--host-resolver-rules=MAP * ~NOTFOUND', // nothing is loaded from anywhere
      'about:blank',
    ],
    { stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'] },
  )
  const waiting = new Map()
  let received = ''
  let last = 0
  browser.stdio[4].on('data', (data) => {
    received += data
    for (let end = received.indexOf('\0'); end >= 0; end = received.indexOf('\0')) {
      const { id, result, error } = JSON.parse(received.slice(0, end))
      received = received.slice(end + 1)
      waiting.get(id)?.(error === undefined ? result : Promise.reject(new Error(error.message)))
      waiting.delete(id)
    }
  })
  const send = (method, params = {}, sessionId = undefined) =>
    new Promise((resolve) => {
      waiting.set(++last, resolve)
      browser.stdio[3].write(`${JSON.stringify({ id: last, method, params, sessionId })}\0`)
    })

  try {
    const { product } = await send('Browser.getVersion')
    console.log(product)
    const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
    await work((method, params) => send(method, params, sessionId))
    await send('Browser.close')
  } finally {
    browser.kill()
    await pause(500) // the browser lets go of its files
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
    } catch {
      console.error(`Left behind: ${profile}`)
    }
  }
}
