// The project status page (docs/design-task-page-f.md, Part B): its words, worked out from the status read only.
import type { StatusHeadline } from './types'

// Work with no real progress for longer than this is forgotten. The Worker's `status.FORGET_DAYS` must match
// (worker/tests/test_status.py::test_web_and_worker_share_forget_days reads this line).
export const FORGET_DAYS = 7

export interface HeadlineParts { moving: string | null; waiting: string | null; you: string | null; forgotten: string | null; top: string | null }

// `6 moving, 4 waiting, 1 waits on you, 16 forgotten · 8 in <epic>`, as parts (an empty group's words are left out); null
// when all are empty, which reads `Nothing waits and nothing is forgotten`.
export function headlineParts(h: StatusHeadline): HeadlineParts | null {
  if (!h.moving && !h.waiting && !h.waits_on_you && !h.forgotten) return null
  const top = h.top_epic && h.forgotten
    ? `${h.top_epic.count} ${h.top_epic.title ? `in ${h.top_epic.title}` : 'with no epic'}` : null
  return {
    moving: h.moving ? `${h.moving} moving` : null,
    waiting: h.waiting ? `${h.waiting} waiting` : null,
    you: h.waits_on_you ? `${h.waits_on_you} ${h.waits_on_you === 1 ? 'waits' : 'wait'} on you` : null,
    forgotten: h.forgotten ? `${h.forgotten} forgotten` : null,
    top,
  }
}

const TZ = 'Asia/Jakarta'
const WEEKDAY = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, weekday: 'long' })
const DAY_MON = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, day: 'numeric', month: 'short' })

// `21 Nov`, in WIB.
export const shortDate = (at: number): string => DAY_MON.format(new Date(at * 1000))

// `Monday 14 Dec`, in WIB.
export const dayWords = (at: number): string => `${WEEKDAY.format(new Date(at * 1000))} ${shortDate(at)}`

// How long a Needs you item has waited: `waiting 50 min`, `waiting 17 h` (up to two days), `waiting 3 days`.
export function waitedWords(at: number, now: number): string {
  const s = Math.max(0, now - at)
  if (s < 3600) return `waiting ${Math.max(1, Math.floor(s / 60))} min`
  if (s < 48 * 3600) return `waiting ${Math.floor(s / 3600)} h`
  return `waiting ${Math.floor(s / 86400)} days`
}

// `DEMO-188` -> `#188`, as the update lines end; a key without a number stays as it is.
export function keyNumber(key: string): string {
  const m = /-(\d+)$/.exec(key)
  return m ? `#${m[1]}` : key
}

// A task that claims to be in progress with nothing running: its summary, then what the read knows.
export function stuckText(summary: string, at: number): string {
  const s = summary.trim()
  return `${s}${/[.!?]$/.test(s) ? '' : '.'} Marked in progress; nothing has moved since ${shortDate(at)}.`
}
