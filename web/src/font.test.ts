import { expect, it } from 'vitest'
import css from './index.css?raw'
import main from './main.tsx?raw'

// Every source file of the app as text (this test excluded: it has to name the old font to forbid it).
const sources = import.meta.glob(['./**/*.{ts,tsx}', '!./font.test.ts'], { query: '?raw', import: 'default', eager: true }) as
  Record<string, string>

it('test_main_imports_dm_sans_only', () => {
  expect(main).toContain("import '@fontsource-variable/dm-sans'")
  expect(Object.keys(sources).length).toBeGreaterThan(20)
  const named = Object.entries({ ...sources, './index.css': css })
    .filter(([, text]) => /geist/i.test(text)).map(([path]) => path)
  expect(named).toEqual([])
})

it('test_font_stack_starts_with_dm_sans_and_has_fallbacks', () => {
  // Every family value the stylesheet sets: font-family, the --font-sans token and the font shorthand that names a family.
  const values = [
    ...[...css.matchAll(/font-family:\s*([^;}]+)/g)].map((m) => m[1]),
    ...[...css.matchAll(/--font-sans:\s*([^;}]+)/g)].map((m) => m[1]),
    ...[...css.matchAll(/(?<![-\w])font:\s*([^;}]+)/g)].map((m) => m[1]).filter((v) => /['"]|sans-serif/.test(v)),
  ].map((v) => v.trim())
  expect(values.length).toBeGreaterThanOrEqual(2)
  for (const v of values) {
    const family = v.replace(/^[^'"]*?(?=['"])/, '')  // the shorthand's size/line-height part goes first
    expect(family.startsWith("'DM Sans Variable'"), v).toBe(true)
    expect(v.endsWith('sans-serif'), v).toBe(true)
  }
})
