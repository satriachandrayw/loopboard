import { personName } from './activity'
import type { TaskWait } from './types'

// A booked check this long past with nothing moved since is overdue. Mirrors WAKE_GRACE_SECONDS in
// worker/src/loopboard/waits.py (worker/tests/test_wait_label_shared.py).
export const WAKE_GRACE_SECONDS = 2 * 3600

const TZ = 'Asia/Jakarta'
const DAY = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' })
const HM = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false })
const WD = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, weekday: 'short' })
const DM = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, day: 'numeric', month: 'short' })

// Whole calendar days (WIB) from `now` to `at`.
function dayDiff(at: number, now: number): number {
  const day = (s: number) => Date.parse(`${DAY.format(new Date(s * 1000))}T00:00:00Z`) / 86400000
  return Math.round(day(at) - day(now))
}

// A wake time in WIB words, like the board's other times: `23:30 today`, `tomorrow 09:00`, `yesterday 19:30`,
// `Mon 09:00` within the coming week, else `13 Jan`.
export function wakeWhen(at: number, now: number): string {
  const d = new Date(at * 1000)
  const hm = HM.format(d)
  const days = dayDiff(at, now)
  if (days === 0) return `${hm} today`
  if (days === 1) return `tomorrow ${hm}`
  if (days === -1) return `yesterday ${hm}`
  if (days > 1 && days < 7) return `${WD.format(d)} ${hm}`
  return DM.format(d)
}

// The part after the dot: when the next check is, or that it was due, or that nothing is booked.
export function waitTail(w: TaskWait, now: number): string {
  if (w.until === null) return 'nothing scheduled'
  if (w.until > now) {
    const when = wakeWhen(w.until, now)
    return w.event ? `goes on after ${w.event}, or ${when}` : `next check ${when}`
  }
  return `check was due ${wakeWhen(w.until, now)}`
}

// The tail with who goes on then (loopboard#133): `next check Mon 09:00, then Hermes picks it up`. `agent` stands in
// when the wait names none (an older server).
export function waitWhen(w: TaskWait, now: number, agent?: string | null): string {
  return [waitTail(w, now), waitWho(w, now, agent)].filter(Boolean).join(', ')
}

// Whose words the note is (loopboard#134): it often starts with what is finished, so it is quoted, not called the wait.
export const noteBy = (w: TaskWait, agent?: string | null): string =>
  w.agent ?? agent ? `${personName(`agent:${w.agent ?? agent}`)} says:` : 'Its note:'

// Who goes on then, without the time: `then Hermes picks it up`; null when nobody is named.
export function waitWho(w: TaskWait, now: number, agent?: string | null): string | null {
  const name = w.agent ?? agent
  if (!name) return null
  const who = personName(`agent:${name}`)
  if (w.until === null) return `${who} has it`
  return w.until > now ? `then ${who} picks it up` : `${who} has not picked it up yet`
}

// The label a waiting card shows (GitHub issue #7): `Waiting: <what> · next check <when>`.
export function waitLabel(w: TaskWait, now: number): string {
  return `Waiting: ${w.what} · ${waitTail(w, now)}`
}

// A check is booked, or just came due: the card is waiting, not idle, so the label stands in for the heartbeat's
// Not working.
export function waitBooked(w: TaskWait | undefined | null, now: number): boolean {
  if (!w || w.until === null || w.state === 'none' || w.state === 'overdue') return false
  return w.until > now || now - w.until <= WAKE_GRACE_SECONDS
}
