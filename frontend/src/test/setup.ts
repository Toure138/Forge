import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'
import { unexpectedRequests } from './fetch'

// The default, 1 s, is too short for code loaded on demand (formulas, colours) on a busy computer.
configure({ asyncUtilTimeout: 10_000 })

afterEach(() => {
  cleanup()
  const unexpected = unexpectedRequests.splice(0)
  if (unexpected.length > 0) {
    throw new Error(`Requests without a mocked route: ${unexpected.join(', ')}`)
  }
})
