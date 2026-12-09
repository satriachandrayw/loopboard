// Colours for the Tasks board. Labels and project badges are hashed from their name or
// key over fixed palettes, the same way the sidebar picks a project's letter colour.

// Label hues as soft pills. Amber, orange and yellow are reserved for the one "On you"
// flag, so they are never part of this palette. Values are dark enough that 11px pill
// text keeps WCAG AA contrast (4.5:1) on the light tint over the card.
export const LABEL_PALETTE = {
  sky: '#0369a1',
  violet: '#6d28d9',
  teal: '#0f766e',
  rose: '#be123c',
  emerald: '#047857',
  indigo: '#4338ca',
  fuchsia: '#a21caf',
  slate: '#334155',
} as const

export type LabelHue = keyof typeof LABEL_PALETTE

// Hash order; keep it stable, a label's colour may not move between releases.
export const LABEL_HUES = Object.keys(LABEL_PALETTE) as LabelHue[]

// Project letter badges (sidebar and the card's project badge). Pink sits in the slot
// that used to be amber, so amber stays reserved for waiting on you.
export const BADGE_PALETTE = ['#6366f1', '#ec4899', '#14b8a6', '#ef4444', '#a855f7', '#22c55e', '#64748b', '#0ea5e9']

// Sum of character codes modulo the palette length: stable for a name, spread over hues.
export const hashName = (name: string, size: number) =>
  [...name].reduce((n, c) => n + c.charCodeAt(0), 0) % size

export const labelHue = (name: string): LabelHue => LABEL_HUES[hashName(name, LABEL_HUES.length)]

export const labelColor = (name: string): string => LABEL_PALETTE[labelHue(name)]

export const projectBadgeColor = (key: string): string => BADGE_PALETTE[hashName(key, BADGE_PALETTE.length)]
