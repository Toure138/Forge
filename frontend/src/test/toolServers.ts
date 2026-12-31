import type { PluggableApplication, ToolServerAdmin } from '../lib/api'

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
  connection: null,
  sign_in: 'shared',
  scopes: [],
}

export const PLUGGABLE: PluggableApplication = {
  name: 'Notion',
  family: 'work',
  url: 'https://mcp.notion.com/mcp',
  host: 'mcp.notion.com',
  example: null,
  sign_ins: ['person', 'shared'],
  key_guide: 'https://developers.notion.com/guides/mcp',
  app_guide: null,
  state: 'verified',
}
export const pluggableOne = (name: string, state: PluggableApplication['state']): PluggableApplication => ({
  ...PLUGGABLE,
  name,
  state,
  host: `${name.toLowerCase()}.example.com`,
})
