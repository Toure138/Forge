import { expect, it, vi } from 'vitest'
import { json, mockFetch } from './fetch'

it('sans réponse simulée, aucune requête ne sort, même après la fin d’un test', async () => {
  mockFetch({ 'GET /api/me': json({}) })
  expect((await fetch('/api/me')).ok).toBe(true)
  vi.restoreAllMocks()
  await expect(fetch('http://localhost:5173/api/me')).rejects.toThrow('No network in the tests.')
})
