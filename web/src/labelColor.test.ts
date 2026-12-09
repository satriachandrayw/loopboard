import { expect, it } from 'vitest'
import { BADGE_PALETTE, LABEL_HUES, LABEL_PALETTE, labelColor, labelHue, projectBadgeColor } from './labelColor'

// Amber, orange and yellow are reserved for the one `On you` flag on a card.
const RESERVED = ['amber', 'orange', 'yellow']
const RESERVED_HEX = ['#f59e0b', '#f97316', '#eab308', '#facc15', '#fbbf24', '#fb923c', '#d97706', '#b45309']

it('test_label_palette_has_the_eight_hues_and_no_amber', () => {
  expect(LABEL_HUES).toEqual(['sky', 'violet', 'teal', 'rose', 'emerald', 'indigo', 'fuchsia', 'slate'])
  for (const hue of LABEL_HUES) expect(RESERVED.some((r) => hue.includes(r))).toBe(false)
  for (const hex of Object.values(LABEL_PALETTE)) {
    expect(RESERVED_HEX).not.toContain(hex.toLowerCase())
    expect(hex).toMatch(/^#[0-9a-f]{6}$/)
  }
})

it('test_label_hash_is_stable_and_spreads_over_the_palette', () => {
  expect(labelHue('web')).toBe(LABEL_HUES[([...'web'].reduce((n, c) => n + c.charCodeAt(0), 0)) % LABEL_HUES.length])
  expect(labelHue('web')).toBe(labelHue('web'))
  expect(labelColor('api')).toBe(labelColor('api'))
  expect(LABEL_HUES.map((h) => LABEL_PALETTE[h])).toContain(labelColor('web'))
  for (const hex of LABEL_HUES.map((h) => labelColor(h))) expect(RESERVED_HEX).not.toContain(hex.toLowerCase())
})

it('test_project_badge_palette_has_pink_in_the_amber_slot', () => {
  expect(BADGE_PALETTE).toHaveLength(8)
  expect(BADGE_PALETTE[1]).toBe('#ec4899')
  for (const hex of BADGE_PALETTE) expect(RESERVED_HEX).not.toContain(hex.toLowerCase())
  // Same hash style as the sidebar: sum of char codes modulo the palette.
  expect(projectBadgeColor('DEMO')).toBe(BADGE_PALETTE[([...'DEMO'].reduce((n, c) => n + c.charCodeAt(0), 0)) % 8])
  expect(projectBadgeColor('DEMO')).toBe(projectBadgeColor('DEMO'))
})
