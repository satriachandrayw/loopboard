import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

// The links line leads with what is still open (#7): a live Orca task carries its item and every finished worker,
// so a card whose item waits read "11 Orca links done" above "Waiting: ...". Now the open link comes first.
afterEach(() => { cleanup() })

// Wed 16 Dec 2026, 22:35 WIB.
const NOW = Date.UTC(2026, 11, 16, 15, 35) / 1000
const H = 3600

it('test_a_waiting_item_beside_finished_workers_reads_waiting_first_above_the_waiting_line', () => {
  const task = taskView(7, 'in_progress', {
    waiting_on: 'source:orca', waiting_since: NOW - 100 * H,
    links_summary: { orca: { count: 11, state: 'done', states: [{ state: 'waiting', count: 1 }, { state: 'done', count: 10 }] } },
    wait: { what: 'Your restart of the gateway', until: NOW + 45 * 60, event: null, state: 'booked' },
  }) as TaskView
  const { container } = render(<TaskCard task={task} nowSeconds={NOW} draggable={false} />)
  expect(container.querySelector('.links')!.textContent).toBe('◎ 11 Orca links: 1 waiting · 10 done')
  expect(container.querySelector('.wait-sched')!.textContent).toBe('Waiting: Your restart of the gateway · next check 23:20 today')
  // the links line sits above the waiting line, as before
  const order = [...container.querySelectorAll('.links, .wait-sched')].map((e) => e.className)
  expect(order[0]).toBe('links')
})

it('test_an_older_server_without_states_reads_as_before', () => {
  const task = taskView(8, 'in_progress', { links_summary: { orca: { count: 11, state: 'done' } } }) as TaskView
  const { container } = render(<TaskCard task={task} nowSeconds={NOW} draggable={false} />)
  expect(container.querySelector('.links')!.textContent).toBe('◎ 11 Orca links done')
})
