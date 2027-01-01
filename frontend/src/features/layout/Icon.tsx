/** Line icons of the interface: the size of their grid, then their path. */
const ICONS = {
  chat: [18, 'M3 3.5h12v8.5H8l-3.5 3V12H3z'],
  bases: [18, 'M3 3h4v12H3zM7 3h4v12H7zM11.5 4l3-.7 2 11-3 .7z'],
  agents: [18, 'M4 6.5h10v8H4zM9 6.5V3M7 10v1.2M11 10v1.2'],
  drive: [18, 'M2.5 14V4h4.5l1.5 2h7v8z'],
  spending: [18, 'M9 15.5a6.5 6.5 0 100-13 6.5 6.5 0 000 13zM9 4.8v8.4M10.9 6.9c-.4-.6-1.1-.9-1.9-.9-1.1 0-1.9.6-1.9 1.4 0 2 3.9 1 3.9 3.2 0 .8-.9 1.4-2 1.4-.9 0-1.6-.3-2-.9'],
  members: [18, 'M9 9a3 3 0 100-6 3 3 0 000 6zM3 15.5c.5-3 2.8-4.5 6-4.5s5.5 1.5 6 4.5'],
  models: [18, 'M3 5h12M3 9h12M3 13h12M6 3.5v3M11 7.5v3M7 11.5v3'],
  journal: [18, 'M4 2.5h10v13H4zM6.5 6h5M6.5 9h5M6.5 12h3'],
  history: [18, 'M3.5 9a5.5 5.5 0 101.8-4.1L3.5 6.5M3.5 3v3.5H7M9 6v3.2l2.2 1.3'],
  servers: [18, 'M3 3.5h12v4.5H3zM3 10h12v4.5H3zM5.5 5.8h.01M5.5 12.3h.01M8.5 5.8H12M8.5 12.3H12'],
  organization: [18, 'M3 15.5V3h7v12.5M10 7h5v8.5M1.5 15.5h15M5.5 6h2M5.5 9h2M5.5 12h2'],
  browser: [18, 'M2.5 3.5h13v11h-13zM2.5 7h13M11.5 7v7.5'],
  applications: [18, 'M3 3h5v5H3zM10 3h5v5h-5zM3 10h5v5H3zM12.5 10v5M10 12.5h5'],
  data: [18, 'M9 7c3.3 0 6-1 6-2.3S12.3 2.5 9 2.5 3 3.5 3 4.7 5.7 7 9 7zM3 4.7v8.6c0 1.2 2.7 2.2 6 2.2s6-1 6-2.2V4.7M3 9c0 1.2 2.7 2.2 6 2.2s6-1 6-2.2'],
  web: [18, 'M9 15.5a6.5 6.5 0 100-13 6.5 6.5 0 000 13zM2.5 9h13M9 2.5c2 1.8 2.8 4 2.8 6.5S11 13.7 9 15.5C7 13.7 6.2 11.5 6.2 9S7 4.3 9 2.5z'],
  mail: [18, 'M2.5 4h13v10h-13zM2.5 5l6.5 5 6.5-5'],
  calendar: [18, 'M3 4.5h12V15H3zM3 8h12M6 3v3M12 3v3'],
  send: [18, 'M15.5 2.5L8 10M15.5 2.5l-4.5 13-3-5.5-5.5-3z'],
  document: [18, 'M4.5 2.5h6l3 3v10h-9zM10.5 2.5v3h3M7 9h4M7 12h4'],
  settings: [18, 'M9 11.3a2.3 2.3 0 100-4.6 2.3 2.3 0 000 4.6zM9 2.5v2M9 13.5v2M2.5 9h2M13.5 9h2M4.4 4.4l1.4 1.4M12.2 12.2l1.4 1.4M13.6 4.4l-1.4 1.4M5.8 12.2l-1.4 1.4'],
  fold: [16, 'M2.5 3h11v10h-11zM6.5 3v10M11 6l-2 2 2 2'],
  activity: [18, 'M2.5 9h3l2-5 3.5 10 2-5h2.5'],
  menu: [18, 'M3 5h12M3 9h12M3 13h12'],
  favorite: [16, 'M8 2.2l1.8 3.7 4 .6-2.9 2.8.7 4L8 11.4l-3.6 1.9.7-4L2.2 6.5l4-.6z'],
  microphone: [16, 'M8 2a2 2 0 00-2 2v3.5a2 2 0 004 0V4a2 2 0 00-2-2zM3.8 7.5a4.2 4.2 0 008.4 0M8 11.7V14'],
  attach: [16, 'M13 7.5l-5 5a3.2 3.2 0 01-4.5-4.5l5.3-5.3a2.1 2.1 0 013 3L6.6 10.9a1 1 0 01-1.5-1.5L10 4.6'],
  close: [16, 'M4 4l8 8M12 4l-8 8'],
  back: [16, 'M10 3L5 8l5 5'],
  add: [16, 'M8 3v10M3 8h10'],
  select: [16, 'M5 6l3-3 3 3M5 10l3 3 3-3'],
  down: [16, 'M4.5 6.5L8 10l3.5-3.5'],
  download: [16, 'M8 2v8M4.5 7L8 10.5 11.5 7M3 14h10'],
  more: [16, 'M3.5 8h.01M8 8h.01M12.5 8h.01'],
  check: [16, 'M3 8.5l3.2 3.2L13 4.5'],
  remove: [16, 'M3 4.5h10M6.5 4.5v-2h3v2M4.5 4.5l.5 9h6l.5-9M7 7v4M9 7v4'],
  running: [16, 'M8 2a6 6 0 106 6'],
  skipped: [16, 'M3 4l4.5 4L3 12M8.5 4L13 8l-4.5 4'],
  stopped: [16, 'M4 4h8v8H4z'],
} as const

export type IconName = keyof typeof ICONS

/** Decorative: the text beside it, or the `aria-label` of its button, says what it means. */
export function Icon({ name, className = 'size-4' }: { name: IconName; className?: string }) {
  const [size, path] = ICONS[name]
  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={`shrink-0 ${className}`}
    >
      <path d={path} />
    </svg>
  )
}

/** The mark of Forge, beside its name. */
export function Brand() {
  return (
    <p className="flex items-center gap-2.5 text-xl font-bold">
      <svg viewBox="0 0 24 24" aria-hidden="true" className="size-6.5 text-brand">
        <path
          fill="currentColor"
          d="M2 6h20v3.2c-4.4 0-7 1.7-7 4.3V15h3v3.5H6V15h3v-1.5C9 10.6 6.5 9.2 2 9.2z"
        />
      </svg>
      Forge
    </p>
  )
}
