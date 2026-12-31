import { expect, it } from 'vitest'
import type { ChoiceView } from './api'
import { choiceSentence, mostSentence } from './choice'

const choice = (mode: ChoiceView['mode']): ChoiceView => ({
  mode,
  agent: 'rag',
  rule: 'one_answer',
  mode_by: 'automatic',
  model: { id: 'm', provider: 'google_genai', display_name: 'Gemini 4 Hydrogen' },
  model_by: 'automatic',
  max_cost_usd: 2.21,
  cost_of: 'answer',
  suggested: null,
  needs_bases: false,
})

it('le coût maximum reste sur la ligne d’une analyse, pas sur celle d’une question (spec 050, AC-7)', () => {
  expect(choiceSentence(choice('question'))).toBe('Question sur documents · Gemini 4 Hydrogen')
  expect(choiceSentence(choice('direct'))).toBe('Réponse directe · Gemini 4 Hydrogen')
  expect(choiceSentence(choice('analysis'))).toMatch(/Gemini 4 Hydrogen · 2,21\s\$ au plus$/)
  expect(mostSentence(choice('question'))).toMatch(/^2,21\s\$ au plus$/)
})
