import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskBrief from './TaskBrief'
import { asServed } from '../test/asServed'
import type { TaskDetailResponse, TaskLink, TaskWait } from '../types'

// A scheduled wait (#7): Next says when the next check is, and the marker gives way to Waiting instead of
// Not working while a check is booked.
afterEach(cleanup)

// Wed 16 Dec 2026, 22:35 WIB.
const NOW = Date.UTC(2026, 11, 16, 15, 35) / 1000
const H = 3600

const orca = (extra: Partial<TaskLink> = {}): TaskLink => asServed({
  id: 1, ref: 'orca:bot#96', source: 'orca', external_id: 'bot#96', title: 'Pilot', url: null,
  status_category: 'in_progress', category: 'in_progress', owner: 'agent:bot', waiting_on: 'source:orca',
  last_activity_at: NOW - 10 * H, merged_at: null, live_at: null, stalled: false,
  next_step: 'VPS unreachable since 09:30 14 Dec', ...extra,
} as TaskLink)

const task = (wait?: TaskWait, extra: Partial<TaskDetailResponse> = {}) => ({
  key: 'DEMO-150', status: 'in_progress', goal: 'Pilot phase 0.', description: 'Long.', reason: 'In progress',
  waiting_on: 'source:orca', flags: [], ask: null, links: [orca()], last: null, created_at: NOW - 50 * H,
  agent_state: { state: 'not_working', agent: 'bot', beat_at: NOW - 60 * H }, ...(wait ? { wait } : {}), ...extra,
}) as unknown as TaskDetailResponse

const dd = (name: string) => [...screen.getByRole('region', { name: 'Brief' }).querySelectorAll('.brief-row')]
  .find((r) => r.querySelector('dt')!.textContent === name)!.querySelector('dd')!
const aside = () => screen.getByRole('region', { name: 'Brief' }).querySelector('.panel-h .marker')

it('test_booked_check_reads_waiting_with_the_next_check', () => {
  render(<TaskBrief task={task({ what: 'VPS unreachable since 09:30 14 Dec', until: NOW + 45 * 60, event: null, state: 'booked' })} now={NOW} />)
  expect(aside()!.textContent).toBe('Waiting')
  expect(aside()!.classList.contains('waiting')).toBe(true)
  // Next alone says it all (loopboard#133), so Now does not say the same words.
  expect(dd('Now').querySelector('.brief-now')!.textContent).toBe('Nothing is running')
  expect(dd('Next').querySelector('.next-for')!.textContent).toBe('Waits for: VPS unreachable since 09:30 14 Dec')
  expect(dd('Next').querySelector('.npill')!.textContent).toBe('Waiting')
  expect(dd('Next').querySelector('.next-text')!.textContent).toBe('next check 23:20 today')
  expect(dd('Now').querySelector('.marker-note')).toBeNull()
})

it('test_an_event_wait_says_what_wakes_it', () => {
  const links = [orca({ next_step: 'A different line' })]
  render(<TaskBrief task={task({ what: 'CI on #459', until: NOW + 36 * H, event: 'checks of #459', state: 'booked' }, { links })} now={NOW} />)
  expect(dd('Next').querySelector('.next-text')!.textContent).toBe('wakes on checks of #459, latest Fri 10:35')
  expect(dd('Next').querySelector('.next-for')!.textContent).toBe('Waits for: CI on #459')
})

it('test_overdue_check_keeps_not_working_and_says_when_it_was_due', () => {
  render(<TaskBrief task={task({ what: 'VPS unreachable since 09:30 14 Dec', until: NOW - 3 * H, event: null, state: 'overdue' })} now={NOW} />)
  expect(aside()!.textContent).toBe('Not working')
  expect(dd('Next').querySelector('.next-text')!.textContent).toBe('check was due 19:35 today')
})

it('test_nothing_scheduled_keeps_the_marker', () => {
  render(<TaskBrief task={task({ what: 'VPS unreachable since 09:30 14 Dec', until: null, event: null, state: 'none' })} now={NOW} />)
  expect(aside()!.textContent).toBe('Not working')
  expect(dd('Next').querySelector('.next-text')!.textContent).toBe('nothing scheduled')
})

it('test_without_a_wait_next_reads_as_before', () => {
  render(<TaskBrief task={task()} now={NOW} />)
  expect(aside()!.textContent).toBe('Not working')
  expect(dd('Next').querySelector('.npill')!.textContent).toBe('Waiting on orca')
  expect(dd('Next').querySelector('.next-text')).toBeNull()
})

// With no beat stored, the links-only marker read the Waiting Orca item itself as Running. A task with a wait has
// no active run (the Worker drops the wait while one runs), so: Waiting while a check is booked, else Not running.
it('test_links_only_running_gives_way_to_the_wait', () => {
  const noBeat = { agent_state: undefined }
  render(<TaskBrief task={task({ what: 'VPS unreachable since 09:30 14 Dec', until: NOW + 45 * 60, event: null, state: 'booked' }, noBeat)} now={NOW} />)
  expect(aside()!.textContent).toBe('Waiting')
  cleanup()
  render(<TaskBrief task={task({ what: 'VPS unreachable since 09:30 14 Dec', until: NOW - 3 * H, event: null, state: 'overdue' }, noBeat)} now={NOW} />)
  expect(aside()!.textContent).toBe('Not running')
  cleanup()
  render(<TaskBrief task={task(undefined, noBeat)} now={NOW} />)
  expect(aside()!.textContent).toBe('Running')
})
