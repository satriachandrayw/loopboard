import { expect, it } from 'vitest'
import css from './index.css?raw'
import detail from './screens/taskDetail.css?raw'

it('uppercases only page titles (h1.t), not every .t', () => {
  expect(css).toContain('.top h1.t, h1.t {')
  const upper = css.split('\n').filter((l) => l.includes('text-transform: uppercase') && /\.t\b/.test(l))
  expect(upper.every((l) => l.includes('h1.t'))).toBe(true)
  expect(css).not.toMatch(/\.top \.t, \.t \{[^}]*uppercase/)
})

it('the links table wraps the title at word gaps, and the status column stays narrow', () => {
  expect(detail).toContain('.prop dd > table.t { width: 100%; table-layout: auto; }')
  expect(detail).toContain('overflow-wrap: break-word; word-break: normal; white-space: normal;')
  expect(detail).toContain('.prop dd table.t td:last-child { width: 1%; white-space: nowrap; }')
})
