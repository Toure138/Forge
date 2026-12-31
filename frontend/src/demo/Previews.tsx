import { useId } from 'react'
import { Answer } from '../features/answer/Answer'
import { Gallery } from '../features/answer/Gallery'
import { Attachments } from '../features/chat/Attachments'
import { ChatFrame } from '../features/chat/ChatFrame'
import { Sources } from '../features/chat/Sources'
import type { AttachmentsOf } from '../features/chat/useAttachments'
import { useSourceViewer } from '../features/chat/useCitationViewer'
import { PreviewLoader } from '../features/previews/usePreview'
import {
  PREVIEW_ANSWER,
  PREVIEW_FILES,
  PREVIEW_GALLERY,
  PREVIEW_SOURCES,
  drawPreview,
  readPreviewSource,
} from './previewSamples'

const ORG = 'org-demo'
const BLOCKS = [PREVIEW_GALLERY]
const NUMBERS = PREVIEW_SOURCES.map(({ n }) => n)
const nothing = () => {}

/** Three files, that nothing changes here. */
const FILES: AttachmentsOf = {
  orgId: ORG,
  conversationId: null,
  chosen: [],
  list: { attachments: PREVIEW_FILES, volume: { used_bytes: 3_000_000, limit_bytes: 1024 ** 3 } },
  error: null,
  announcement: '',
  isSending: false,
  deleting: null,
  deleteError: null,
  hasWaiting: false,
  confidential: undefined,
  chooseExample: nothing,
  choose: nothing,
  setLevel: nothing,
  readLong: nothing,
  retry: nothing,
  replaceWithTable: nothing,
  drop: nothing,
  send: async () => {},
  takePublic: async () => null,
  takeCompany: async () => null,
  takeDrive: async () => null,
  refresh: async () => {},
  refreshing: null,
  refreshed: null,
  reload: async () => {},
  picking: null,
  pick: nothing,
  remove: async () => {},
  announceKept: nothing,
  reset: nothing,
}

/** Spec 028: the page of a source, the gallery, the attached images, drawn by the page itself. */
export function Previews() {
  const titleId = useId()
  const viewer = useSourceViewer('answer-previews', readPreviewSource, PREVIEW_SOURCES)
  const onCite = (n: number, returnTo: HTMLElement) =>
    viewer.open(n, { returnTo, moveFocus: true })
  return (
    <PreviewLoader value={drawPreview}>
      <section aria-labelledby={titleId} data-previews className="space-y-3 border-t border-line pt-4">
        <h2 id={titleId} className="text-lg font-semibold">
          Images et pages
        </h2>
        <div className="h-176 overflow-hidden rounded-lg border border-line">
          <ChatFrame title="Visite fictive">
            <div className="mr-(--source) min-h-0 flex-1 space-y-6 overflow-y-auto px-4 py-6 split:px-7">
              <div className="text-[1.0625rem] leading-[1.75]">
                <Answer
                  text={PREVIEW_ANSWER}
                  blocks={BLOCKS}
                  citationNumbers={NUMBERS}
                  openNumber={viewer.opened?.n}
                  onCite={onCite}
                />
              </div>
              <Gallery
                orgId={ORG}
                blocks={BLOCKS}
                sources={PREVIEW_SOURCES}
                openNumber={viewer.opened?.n}
                onCite={onCite}
              />
              <Sources orgId={ORG} sources={PREVIEW_SOURCES} viewer={viewer} canDownload={false} />
              <Attachments files={FILES} canAdd={false} hasStarted onNew={nothing} />
            </div>
          </ChatFrame>
        </div>
      </section>
    </PreviewLoader>
  )
}
