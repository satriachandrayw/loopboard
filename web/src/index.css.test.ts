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

it('the task detail stacks when its own box is narrow (tablet split), not only on a narrow viewport', () => {
  expect(detail).toContain('.task-detail { container-type: inline-size; container-name: td; }')
  expect(detail).toContain('@container td (max-width: 760px) {')
  const block = detail.slice(detail.indexOf('@container td'))
  expect(block).toContain('.td-cols { grid-template-columns: minmax(0, 1fr);')
  expect(block).toContain('.td-side { position: static; }')
})

it('the epic chip key stays on one line in the properties column', () => {
  expect(detail).toContain('.td-side .echip { min-width: 0; max-width: 100%; }')
  expect(detail).toContain('.td-side .echip .ekey { flex: none; white-space: nowrap; }')
})
