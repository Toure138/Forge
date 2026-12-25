import { describe, expect, it } from 'vitest'
import { barScale, curveScale, dayScale } from './scale'

describe('échelles', () => {
  it('zéro, négatifs : une barre part toujours de zéro', () => {
    // 80 and 100: a bar of 80 is four fifths of the other, not a stub.
    expect([0, 80, 100].map(barScale([80, 100]))).toEqual([0, 80, 100])
    expect([-50, 0, 150].map(barScale([150, -50]))).toEqual([0, 25, 100])
    expect([-10, -5, 0].map(barScale([-10, -5]))).toEqual([0, 50, 100])
    expect(barScale([0, 0])(0)).toBe(0)
  })

  it('vraie distance : un mois, puis dix', () => {
    const at = dayScale([0, 31, 334])
    expect([0, 31, 334].map((day) => Math.round(at(day)))).toEqual([0, 9, 100])
  })

  it('une courbe part de zéro si la plus petite valeur est loin de la plus grande', () => {
    expect(curveScale([10, 20]).fromZero).toBe(true)
    expect(curveScale([10, 20]).at(10)).toBe(50)
    expect(curveScale([11, 20]).fromZero).toBe(false)
    expect(curveScale([11, 20]).at(11)).toBe(0)
    // The same below zero, and always when zero is between the two.
    expect([curveScale([-20, -10]), curveScale([-20, -11]), curveScale([-1, 99])].map(({ fromZero }) => fromZero)).toEqual([true, false, true])
    expect(curveScale([-20, -10]).at(0)).toBe(100)
    expect(curveScale([7, 7]).at(7)).toBe(50)
  })
})
