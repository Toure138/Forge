import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { apiError, callsTo, mockFetch } from '../../test/fetch'
import { jpeg, previewRef, previewRoute, stubObjectUrls } from '../../test/previews'
import { EnlargeButton } from './PreviewDialog'

const LABEL = 'Page 3 de « Rapport visite.pdf »'
let urls: ReturnType<typeof stubObjectUrls>
beforeEach(() => (urls = stubObjectUrls()))
afterEach(() => {
  urls.restore()
  vi.restoreAllMocks()
})

function show(onGone?: () => void) {
  const behind = vi.fn()
  render(
    <div onKeyDown={behind}>
      <EnlargeButton
        orgId="org-acme"
        image={previewRef(1, 1600, 1200)}
        label={LABEL}
        className=""
        onGone={onGone}
      >
        Agrandir
      </EnlargeButton>
    </div>,
  )
  return behind
}
const open = () => screen.getByRole('button', { name: `Agrandir : ${LABEL}` })

it('au clavier : ouvre, redemande l’image, défile, se ferme, et rend le focus', async () => {
  const spy = mockFetch({ [previewRoute(1)]: jpeg })
  const behind = show()
  expect(spy).not.toHaveBeenCalled()
  open().focus()
  for (const way of ['{Escape}', '{Enter}']) {
    await userEvent.keyboard('{Enter}')
    expect(screen.getByRole('dialog', { name: LABEL })).toHaveAttribute('aria-modal', 'true')
    const close = screen.getByRole('button', { name: 'Fermer' })
    expect(close).toHaveFocus()
    expect(await screen.findByRole('img', { name: LABEL })).toHaveAttribute(
      'src',
      expect.stringMatching(/^blob:/),
    )
    // The zone that scrolls, then back: the keyboard never leaves the window.
    await userEvent.tab()
    expect(screen.getByRole('region', { name: 'Image agrandie' })).toHaveFocus()
    await userEvent.tab()
    expect(close).toHaveFocus()
    behind.mockClear()
    await userEvent.keyboard(way)
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(open()).toHaveFocus()
    expect(behind).not.toHaveBeenCalled()
  }
  expect(callsTo(spy, previewRoute(1))).toHaveLength(2)
  expect(urls.revoked).toEqual(['blob:made-1', 'blob:made-2'])
})

it('image retirée depuis : un message ; ou la fenêtre se ferme et le dit à qui l’a ouverte', async () => {
  mockFetch({ [previewRoute(1)]: apiError(404, 'preview_not_found') })
  show()
  await userEvent.click(open())
  expect(await screen.findByRole('alert')).toHaveTextContent("Cette image n'est pas disponible.")
  expect(screen.queryByRole('img')).toBeNull()
  await userEvent.keyboard('{Escape}')
  document.body.replaceChildren()

  const onGone = vi.fn()
  show(onGone)
  await userEvent.click(open())
  await waitFor(() => expect(onGone).toHaveBeenCalledOnce())
  expect(screen.queryByRole('dialog')).toBeNull()
})
