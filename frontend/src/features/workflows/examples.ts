import type { WorkflowStep } from '../../lib/api'
import examples from './examples.json'

/** A workflow written by Forge (spec 019): texts and settings only, neither a base nor a model. */
export interface WorkflowExample {
  id: string
  name: string
  /** What it is for; the description of its copy. */
  description: string
  /** The kind of base that suits it: advice, never the name of a base. */
  suited_base: string
  steps: readonly WorkflowStep[]
}

/** The type is certain: `backend/tests/test_workflow_examples.py` checks the file with Pydantic. */
export const EXAMPLES = examples as readonly WorkflowExample[]
