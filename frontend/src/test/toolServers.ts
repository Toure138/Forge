import type { KeyedApplication, ToolServerAdmin } from '../lib/api'

/** A server of tools (specs 024 and 054), for the tests of the screens. */
export const TOOL_SERVER: ToolServerAdmin = {
  id: 'tickets',
  name: 'Tickets',
  host: 'tools.example.com',
  url: 'https://tools.example.com/mcp',
  level: 'standard',
  secret_set: true,
  host_allowed: true,
  state: 'connected',
  disabled: false,
  tested_at: '2026-12-31T09:00:00Z',
  test: 'connected',
  resource_count: null,
  prompt_count: null,
  registry: null,
  tools: [],
}

export const KEYED: KeyedApplication = {
  name: 'Notion',
  family: 'work',
  url: 'https://mcp.notion.com/mcp',
  host: 'mcp.notion.com',
  example: null,
  guide: 'https://developers.notion.com/guides/mcp',
  state: 'verified',
}
export const keyedOne = (name: string, state: KeyedApplication['state']): KeyedApplication => ({
  ...KEYED,
  name,
  state,
  host: `${name.toLowerCase()}.example.com`,
})
