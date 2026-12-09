import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it } from 'vitest'
import { useSidebarWidth, SIDEBAR_KEY } from '../sidebarWidth'
import SidebarResizer from './SidebarResizer'

function Harness() {
  const { width, setWidth, reset } = useSidebarWidth()
  return <div style={{ '--sidebar-w': `${width}px` } as React.CSSProperties}>
    <SidebarResizer width={width} onChange={setWidth} onReset={reset} />
  </div>
}

beforeEach(() => localStorage.clear())
afterEach(cleanup)

function sep() { return screen.getByRole('separator') }
function now() { return Number(sep().getAttribute('aria-valuenow')) }

it('test_resizer_exposes_separator_semantics', () => {
  render(<Harness />)
  expect(sep().getAttribute('aria-orientation')).toBe('vertical')
  expect(sep().getAttribute('aria-valuemin')).toBe('200')
  expect(sep().getAttribute('aria-valuemax')).toBe('420')
  expect(now()).toBe(240)
  expect(sep().tabIndex).toBe(0)
})

it('test_resizer_arrow_keys_step_16_and_clamp', async () => {
  const u = userEvent.setup()
  render(<Harness />)
  sep().focus()
  await u.keyboard('{ArrowRight}')
  expect(now()).toBe(256)
  await u.keyboard('{ArrowLeft}{ArrowLeft}')
  expect(now()).toBe(224)
  await u.keyboard('{End}')
  expect(now()).toBe(420)
  await u.keyboard('{ArrowRight}')
  expect(now()).toBe(420)
  await u.keyboard('{Home}')
  expect(now()).toBe(200)
  await u.keyboard('{ArrowLeft}')
  expect(now()).toBe(200)
})

it('test_resizer_drag_changes_width_and_clamps', () => {
  render(<Harness />)
  const el = sep()
  el.setPointerCapture = () => {}
  el.releasePointerCapture = () => {}
  fireEvent.pointerDown(el, { clientX: 240, pointerId: 1 })
  fireEvent.pointerMove(el, { clientX: 300, pointerId: 1 })
  expect(now()).toBe(300)
  fireEvent.pointerMove(el, { clientX: 900, pointerId: 1 })
  expect(now()).toBe(420)
  fireEvent.pointerMove(el, { clientX: 0, pointerId: 1 })
  expect(now()).toBe(200)
  fireEvent.pointerUp(el, { pointerId: 1 })
  fireEvent.pointerMove(el, { clientX: 350, pointerId: 1 })
  expect(now()).toBe(200)
})

it('test_resizer_persists_and_restores_width', async () => {
  const u = userEvent.setup()
  const { unmount } = render(<Harness />)
  sep().focus()
  await u.keyboard('{ArrowRight}')
  expect(localStorage.getItem(SIDEBAR_KEY)).toBe('256')
  unmount()
  render(<Harness />)
  expect(now()).toBe(256)
})

it('test_resizer_ignores_out_of_range_stored_width', () => {
  localStorage.setItem(SIDEBAR_KEY, '9999')
  render(<Harness />)
  expect(now()).toBe(420)
  cleanup()
  localStorage.setItem(SIDEBAR_KEY, 'junk')
  render(<Harness />)
  expect(now()).toBe(240)
})

it('test_resizer_double_click_resets_to_default', async () => {
  const u = userEvent.setup()
  render(<Harness />)
  sep().focus()
  await u.keyboard('{End}')
  await u.dblClick(sep())
  expect(now()).toBe(240)
})

it('test_resizer_ignores_other_keys', async () => {
  const u = userEvent.setup()
  render(<Harness />)
  sep().focus()
  await u.keyboard('a')
  expect(now()).toBe(240)
})
