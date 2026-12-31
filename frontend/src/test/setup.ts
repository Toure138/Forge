import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'
import { unexpectedRequests } from './fetch'
import { LARGE_SCREEN, fakeMatchMedia, setScreenWidth } from './screenWidth'

// The default, 1 s, is too short for code loaded on demand (formulas, colours) on a busy computer.
configure({ asyncUtilTimeout: 10_000 })

// What is left once a test took its fake away: a late request (a component that goes tells the
// server) must never reach a real one, such as the Forge that runs on this computer.
globalThis.fetch = () => Promise.reject(new TypeError('No network in the tests.'))

Object.defineProperty(globalThis, 'matchMedia', { configurable: true, value: fakeMatchMedia })

afterEach(() => {
  cleanup()
  setScreenWidth(LARGE_SCREEN)
  const unexpected = unexpectedRequests.splice(0)
  if (unexpected.length > 0) {
    throw new Error(`Requests without a mocked route: ${unexpected.join(', ')}`)
  }
})
