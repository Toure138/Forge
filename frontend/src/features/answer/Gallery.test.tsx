import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { GalleryBlock } from '../../lib/api'
import { SOURCE } from '../../test/analysis'
import { apiError, mockFetch } from '../../test/fetch'
import { HOSTILE_NAME } from '../../test/fixtures'
import { jpeg, previewRef, previewRoute, stubObjectUrls } from '../../test/previews'
import { Gallery } from './Gallery'

const names = ['plan-étage.png', HOSTILE_NAME, 'cour.jpg']
const SOURCES = names.map((document_name, i) => ({ ...SOURCE, n: i + 2, document_name }))
const gallery = (more: number): GalleryBlock => ({
  version: 1,
  id: 'gallery',
  kind: 'gallery',
  items: SOURCES.map(({ n }) => ({ n, image: previewRef(n, 320, 240) })),
  more,
})
const ROUTES = { [previewRoute(2)]: jpeg, [previewRoute(3)]: jpeg, [previewRoute(4)]: jpeg }

let urls: ReturnType<typeof stubObjectUrls>
beforeEach(() => (urls = stubObjectUrls()))
afterEach(() => {
  urls.restore()
  vi.restoreAllMocks()
})

it('vignettes, numéros, flèches, un seul arrêt, Entrée ouvre la source (FR-13, FR-28)', async () => {
  mockFetch(ROUTES)
  const onCite = vi.fn()
  const { container } = render(
    <Gallery orgId="org-acme" blocks={[gallery(2)]} sources={SOURCES} onCite={onCite} />,
  )
  const list = screen.getByRole('list', { name: 'Images citées' })
  const buttons = within(list).getAllByRole('button')
  expect(buttons.map((one) => one.textContent)).toEqual(['Source 2', 'Source 3', 'Source 4'])
  expect(buttons[0]).toHaveAccessibleName(
    'Image 1 sur 3 de la galerie, « plan-étage.png ». Ouvrir la source 2',
  )
  const images = await within(list).findAllByRole('img')
  expect(images.map((one) => one.getAttribute('alt'))).toEqual(
    names.map((name, i) => `Image ${i + 1} sur 3 de la galerie, « ${name} »`),
  )
  // A name stays a text: nothing but our own images.
  expect(container.querySelector('img:not([src^="blob:"]), a, script')).toBeNull()
  expect(screen.getByText('2 autres images dans les sources')).toBeInTheDocument()

  await userEvent.tab()
  expect(buttons[0]).toHaveFocus()
  await userEvent.keyboard('{ArrowRight}')
  expect(buttons[1]).toHaveFocus()
  expect(buttons.map((one) => one.tabIndex)).toEqual([-1, 0, -1])
  await userEvent.keyboard('{End}{ArrowRight}')
  expect(buttons[2]).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(onCite).toHaveBeenCalledExactlyOnceWith(4, buttons[2])
  await userEvent.tab()
  expect(document.body).toHaveFocus()
})

it('une seule autre image ; une vignette refusée le dit, sa source s’ouvre encore', async () => {
  mockFetch({ ...ROUTES, [previewRoute(3)]: apiError(404, 'preview_not_found') })
  const onCite = vi.fn()
  render(<Gallery orgId="org-acme" blocks={[gallery(1)]} sources={SOURCES} onCite={onCite} />)
  expect(screen.getByText('1 autre image dans les sources')).toBeInTheDocument()
  await userEvent.click(await screen.findByText('Indisponible'))
  expect(onCite.mock.calls[0][0]).toBe(3)
})

it('sans galerie donnée par le serveur : rien', () => {
  const { container } = render(
    <Gallery orgId="org-acme" blocks={[]} sources={SOURCES} onCite={vi.fn()} />,
  )
  expect(container).toBeEmptyDOMElement()
})
