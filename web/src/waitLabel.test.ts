import { describe, expect, it } from 'vitest'
import type { TaskWait } from './types'
import { WAKE_GRACE_SECONDS, waitBooked, waitLabel, waitTail, wakeWhen } from './waitLabel'

// Wed 16 Dec 2026, 22:35 WIB (15:35 UTC).
const NOW = Date.UTC(2026, 11, 16, 15, 35) / 1000
const wib = (day: number, h: number, m = 0, month = 11, year = 2026) => Date.UTC(year, month, day, h - 7, m) / 1000
const w = (extra: Partial<TaskWait> = {}): TaskWait => ({ what: 'Quiet week runs', until: null, event: null, state: 'none', ...extra })

describe('wakeWhen', () => {
  it('test_wake_times_in_wib_words', () => {
    expect(wakeWhen(wib(16, 23, 30), NOW)).toBe('23:30 today')
    expect(wakeWhen(wib(17, 0, 20), NOW)).toBe('tomorrow 00:20')
    expect(wakeWhen(wib(18, 10), NOW)).toBe('Fri 10:00')
    expect(wakeWhen(wib(21, 9), NOW)).toBe('Mon 09:00')
    expect(wakeWhen(wib(24, 9), NOW)).toBe('24 Dec')
    expect(wakeWhen(wib(13, 9, 0, 0, 2027), NOW)).toBe('13 Jan')
    expect(wakeWhen(wib(16, 19, 30), NOW)).toBe('19:30 today')
    expect(wakeWhen(wib(15, 19, 30), NOW)).toBe('yesterday 19:30')
    expect(wakeWhen(wib(10, 9), NOW)).toBe('10 Dec')
  })
})

describe('waitLabel', () => {
  it('test_booked_wake_reads_next_check', () => {
    expect(waitLabel(w({ until: wib(21, 9), state: 'booked' }), NOW)).toBe('Waiting: Quiet week runs · next check Mon 09:00')
    expect(waitLabel(w({ until: wib(16, 23, 30), state: 'booked' }), NOW)).toBe('Waiting: Quiet week runs · next check 23:30 today')
  })

  it('test_event_wait_reads_wakes_on_with_its_latest', () => {
    const ev = w({ what: 'CI and review on PR #459 and #460', until: wib(18, 10), event: 'checks of #459', state: 'booked' })
    expect(waitLabel(ev, NOW)).toBe('Waiting: CI and review on PR #459 and #460 · goes on after checks of #459, or Fri 10:00')
  })

  it('test_nothing_booked', () => {
    expect(waitLabel(w(), NOW)).toBe('Waiting: Quiet week runs · nothing scheduled')
  })

  it('test_past_wake_reads_check_was_due', () => {
    expect(waitTail(w({ until: wib(16, 19, 30), state: 'overdue' }), NOW)).toBe('check was due 19:30 today')
    expect(waitTail(w({ until: wib(16, 22), state: 'due' }), NOW)).toBe('check was due 22:00 today')
    // a page left open past a booked wake says it was due, never a check in the past
    expect(waitTail(w({ until: NOW - 60, state: 'booked' }), NOW)).toBe(`check was due ${wakeWhen(NOW - 60, NOW)}`)
  })
})

describe('waitBooked', () => {
  it('test_booked_and_just_due_count_overdue_and_none_do_not', () => {
    expect(waitBooked(w({ until: NOW + 60, state: 'booked' }), NOW)).toBe(true)
    expect(waitBooked(w({ until: NOW - 60, state: 'due' }), NOW)).toBe(true)
    expect(waitBooked(w({ until: NOW - WAKE_GRACE_SECONDS - 1, state: 'due' }), NOW)).toBe(false)
    expect(waitBooked(w({ until: NOW - 3 * 3600, state: 'overdue' }), NOW)).toBe(false)
    expect(waitBooked(w(), NOW)).toBe(false)
    expect(waitBooked(undefined, NOW)).toBe(false)
  })
})
