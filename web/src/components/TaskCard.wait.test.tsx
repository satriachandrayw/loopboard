import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

// A scheduled wait (#7): the card's waiting line says what it waits on and when the next check is.
afterEach(() => { cleanup() })

// Wed 16 Dec 2026, 22:35 WIB.
const NOW = Date.UTC(2026, 11, 16, 15, 35) / 1000
const H = 3600
const show = (extra: Record<string, unknown>) => render(
  <TaskCard task={taskView(7, 'in_progress', { waiting_on: 'source:orca', waiting_since: NOW - 100 * H, ...extra }) as TaskView}
    nowSeconds={NOW} draggable={false} />)

it('test_booked_wake_shows_the_label_not_the_waiter', () => {
  const { container } = show({ wait: { what: 'VPS back after the outage', until: NOW + 45 * 60, event: null, state: 'booked' } })
  const line = container.querySelector('.wait-sched')!
  expect(line.textContent).toBe('Waiting: VPS back after the outage · next check 23:20 today')
  expect(line.getAttribute('title')).toBe(line.textContent)
  expect(container.querySelector('.wait-source')).toBeNull()
  expect(container.querySelector('.flag-stalled')).toBeNull()
})

// The what is the part that gets cut (one line, ellipsis); the when has its own element, outside the cut.
it('test_the_when_is_apart_from_the_what_so_only_the_what_is_cut', () => {
  const long = 'Your restart of the gateway, and the read-out of new decisions on Thu 17 Dec 19:30'
  const { container } = show({ wait: { what: long, until: NOW + 45 * 60, event: null, state: 'booked' } })
  expect(container.querySelector('.wait-what')!.textContent).toBe(`Waiting: ${long}`)
  expect(container.querySelector('.wait-when')!.textContent).toBe('next check 23:20 today')
  expect(container.querySelector('.wait-what')!.contains(container.querySelector('.wait-when'))).toBe(false)
  expect(container.querySelector('.wait-when')!.classList.contains('stl')).toBe(false)
})

it('test_event_wait_and_nothing_scheduled', () => {
  const ev = show({ wait: { what: 'CI on #459', until: NOW + 36 * H, event: 'checks of #459', state: 'booked' } })
  expect(ev.container.querySelector('.wait-sched')!.textContent).toBe('Waiting: CI on #459 · goes on after checks of #459, or Fri 10:35')
  cleanup()
  const none = show({ wait: { what: 'The trial readout', until: null, event: null, state: 'none' } })
  expect(none.container.querySelector('.wait-sched')!.textContent).toBe('Waiting: The trial readout · nothing scheduled')
})

it('test_overdue_check_is_stalled_and_says_when_it_was_due', () => {
  const { container } = show({ stalled: true,
    wait: { what: 'The weekly readout', until: NOW - 3 * H, event: null, state: 'overdue' } })
  const line = container.querySelector('.wait-sched')!
  expect(line.textContent).toBe('Waiting: The weekly readout · check was due 19:35 today')
  expect(line.querySelector('.wait-when.stl')!.textContent).toBe('check was due 19:35 today')
  expect(container.querySelector('.flag-stalled')!.textContent).toBe('Stalled')
  expect(container.querySelector('article')!.classList.contains('stalled')).toBe(true)
})

it('test_no_wait_keeps_the_waiter_and_age', () => {
  const { container } = show({})
  expect(container.querySelector('.wait-sched')).toBeNull()
  expect(container.querySelectorAll('.card-facts dd')[1].textContent).toBe('Waiting on orca')
})

it('test_done_or_parked_card_ignores_a_wait', () => {
  const wait = { what: 'x', until: NOW + H, event: null, state: 'booked' }
  const done = render(<TaskCard task={taskView(8, 'done', { wait, last_activity_at: NOW - H }) as TaskView} nowSeconds={NOW} draggable={false} />)
  expect(done.container.querySelector('.wait-sched')).toBeNull()
  cleanup()
  const parked = show({ wait, parked: true })
  expect(parked.container.querySelector('.wait-sched')).toBeNull()
})
