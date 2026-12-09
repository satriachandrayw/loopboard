import { afterEach, expect, it } from 'vitest'
import { applyScale, scaleFor } from './scale'

const setWidth = (w: number) => Object.defineProperty(window, 'innerWidth', { value: w, configurable: true })
afterEach(() => { document.documentElement.style.zoom = '' })

it('test_scale_is_one_up_to_base_width', () => {
  expect(scaleFor(390)).toBe(1)
  expect(scaleFor(1280)).toBe(1)
  expect(scaleFor(1440)).toBe(1)
  expect(scaleFor(NaN)).toBe(1)
})

it('test_scale_grows_with_width_in_005_steps', () => {
  expect(scaleFor(1920)).toBe(1.3)
  expect(scaleFor(1728)).toBe(1.2)
  expect(scaleFor(2160)).toBe(1.5)
})

it('test_scale_caps_at_max', () => {
  expect(scaleFor(2560)).toBe(1.6)
  expect(scaleFor(3840)).toBe(1.6)
})

it('test_apply_scale_sets_root_zoom', () => {
  setWidth(1920)
  applyScale()
  expect(document.documentElement.style.zoom).toBe('1.3')
  setWidth(1200)
  applyScale()
  expect(document.documentElement.style.zoom).toBe('')
})
