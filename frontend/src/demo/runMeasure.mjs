/**
 * Runs the measure of the demonstration page in a browser without a window, and prints its table
 * (spec 025, plan P9). About one minute, on a computer at rest. From `frontend/`:
 *
 *     node src/demo/runMeasure.mjs
 *
 * The page is served by Vite on a port of its own. Nothing goes through the backend. By hand: open
 * `/demo.html` with `pnpm dev`, then « Mesurer ».
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as pause } from 'node:timers/promises'
import { createServer } from 'vite'

const BROWSERS = [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
]
const TIME_LIMIT_MS = 5 * 60_000

const browserPath = BROWSERS.find((path) => existsSync(path))
if (browserPath === undefined) throw new Error('No Chrome nor Edge found.')

const deadline = Date.now() + TIME_LIMIT_MS
const profile = mkdtempSync(join(tmpdir(), 'forge-measure-'))
const server = await createServer({ logLevel: 'error', server: { port: 5199, host: '127.0.0.1' } })
let browser
try {
  await server.listen()
  const page = new URL('/demo.html', server.resolvedUrls.local[0]).href
  browser = spawn(browserPath, [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-extensions',
    '--disable-background-networking',
    '--window-size=1280,900',
    'about:blank',
  ])
  const send = await connect(browser)
  const { targetId } = await send('Target.createTarget', { url: page })
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
  const read = async (expression) => {
    // The page is still loading: asked again.
    const answer = await send('Runtime.evaluate', { expression, returnByValue: true }, sessionId).catch(() => undefined)
    return answer?.result?.value
  }

  await until(() => read(`document.querySelector('[data-measure]') !== null`))
  await read(`document.querySelector('[data-measure]').click()`)
  console.log(await until(() => read(`document.querySelector('[data-report]')?.textContent`)))
  await send('Browser.close').catch(() => undefined)
} finally {
  browser?.kill()
  await server.close()
  await pause(500) // the browser lets go of its files
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  } catch {
    console.error(`Left behind: ${profile}`)
  }
}
process.exit(0) // Vite may keep a watcher open

/** Asks every second, which costs the page next to nothing. */
async function until(ask) {
  while (Date.now() < deadline) {
    const answer = await ask()
    if (answer) return answer
    await pause(1_000)
  }
  throw new Error('Nothing came before the time limit.')
}

/** The DevTools protocol of the browser: its address is on its error output. */
async function connect(process) {
  const address = await new Promise((resolve, reject) => {
    let written = ''
    process.once('error', reject)
    process.once('exit', () => reject(new Error('The browser has stopped.')))
    process.stderr.on('data', (data) => {
      written += data
      const found = /DevTools listening on (ws:\/\/\S+)/.exec(written)
      if (found !== null) resolve(found[1])
    })
  })
  const socket = new WebSocket(address)
  await new Promise((resolve, reject) => {
    socket.onopen = resolve
    socket.onerror = () => reject(new Error('The browser refused the connection.'))
  })
  const waiting = new Map()
  socket.onmessage = ({ data }) => {
    const { id, result, error } = JSON.parse(data)
    const asked = waiting.get(id)
    if (asked === undefined) return
    waiting.delete(id)
    if (error === undefined) asked.resolve(result)
    else asked.reject(new Error(error.message))
  }
  let last = 0
  return (method, params = {}, sessionId = undefined) =>
    new Promise((resolve, reject) => {
      waiting.set(++last, { resolve, reject })
      socket.send(JSON.stringify({ id: last, method, params, sessionId }))
    })
}
