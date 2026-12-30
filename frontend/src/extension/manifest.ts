/**
 * The manifest of the browser copilot (spec 042, ADR-0027): the fewest rights that do the work. A
 * wider one needs a new ADR; `manifest.test.ts` compares the whole of it.
 */

/** The PUBLIC key that fixes the identifier of an extension that no store publishes. Its private
 * half was never kept: only a store would need it. */
export const PUBLIC_KEY =
  'MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAvA72JXkWfzE31AoCAXUiww15N3Nl6BF5SUkl83kTtBIK' +
  'tWVzrNwa7mDlIJ7dwZPM+BgkmnPCTMZoPcuITSvibp9DpZYfMccWZRg7zo/EDS3k5lSIjOEoliDFX1Y99gGYQa2H' +
  'WEPhLMuFKFilEeQMvR9q7HifOCJyi1l8fRGj1ao3eBi8udvB1LyfleRx5OSoc7lw0lj1dL98oWNvnpbtShUfxdK5' +
  'auLkULPjV589IAo6g+OTR84r/HQFeQazR4P7ULBeVskaclC9ADqjCOJrvI2EDVq/e9ETI9djfGSPTGowiYrVAX6m' +
  '41aOQ2ehdikD23dQDPUAtBUacKZJOhNu/wIDAQAB'

export const DEFAULT_ORIGIN = 'http://localhost:5173'

/** The only Forge that this extension knows: a whole origin, with HTTPS unless on this computer. */
export function forgeOrigin(given: string | undefined): string {
  const url = new URL(given === undefined || given === '' ? DEFAULT_ORIGIN : given)
  const isHere = url.hostname === 'localhost' || url.hostname === '127.0.0.1'
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && isHere)) {
    throw new Error('FORGE_ORIGIN must use HTTPS.')
  }
  if (given && given.replace(/\/$/, '') !== url.origin) {
    throw new Error('FORGE_ORIGIN must be an origin, without any path.')
  }
  return url.origin
}

export function manifest(origin: string) {
  return {
    manifest_version: 3,
    name: 'Forge',
    version: '1.0.0',
    key: PUBLIC_KEY,
    minimum_chrome_version: '116',
    icons: { 128: 'icon.png' },
    action: { default_title: 'Forge' },
    commands: { _execute_action: { suggested_key: { default: 'Alt+Shift+F' } } },
    background: { service_worker: 'background.js', type: 'module' },
    side_panel: { default_path: 'panel.html' },
    permissions: ['activeTab', 'scripting', 'sidePanel', 'storage'],
    host_permissions: [`${origin}/*`],
    // Spec 043 (ADR-0036): none at the installation; asked for one site, at its first use.
    optional_host_permissions: ['https://*/*', 'http://localhost/*', 'http://127.0.0.1/*'],
    externally_connectable: { matches: [`${origin}/*`] },
    incognito: 'not_allowed',
    content_security_policy: {
      extension_pages: [
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "font-src 'self'",
        "img-src 'self' data:",
        `connect-src ${origin}`,
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
      ].join('; '),
    },
  }
}
