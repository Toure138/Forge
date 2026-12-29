import { expect, it } from 'vitest'
import { galleryLabel, sourceLabel } from './previewLabel'

it('textes de remplacement (FR-28)', () => {
  expect(sourceLabel('page', 3, 'Rapport visite.pdf')).toBe('Page 3 de « Rapport visite.pdf »')
  expect(sourceLabel('image', 1, 'plan-étage.png')).toBe('Image « plan-étage.png »')
  expect(sourceLabel('image', 2, 'scan.tiff')).toBe('Image 2 de « scan.tiff »')
  expect(galleryLabel(2, 5, 'plan-étage.png')).toBe('Image 2 sur 5 de la galerie, « plan-étage.png »')
  expect(galleryLabel(1, 1, undefined)).toBe('Image 1 sur 1 de la galerie')
})

it('nom piégé : la balise reste un texte, l’invisible se voit (FR-24)', () => {
  expect(sourceLabel('image', 1, '<b>\u202Egnp')).toBe('Image « <b>U+202Egnp »')
})
