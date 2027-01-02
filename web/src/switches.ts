// The words about switches on the Not live page (loopboard#136). Which group a switch is in and what is late comes from the
// server; here are only the words, and the days in WIB.
import type { NotLiveProject, SwitchBrief, SwitchDate, SwitchRow, Switches } from './types'
import { shortDate } from './status'

const TZ = 'Asia/Jakarta'
const WD = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, weekday: 'short' })
const HM = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const YEAR = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, year: 'numeric' })
const DAY = 86400
const dayNo = (at: number) => Math.floor((at + 7 * 3600) / DAY)

export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
// Not for a name or an abbreviation: only when the second letter is small, or the word is one letter long.
export const low = (s: string) => (/^[A-Z](?=[a-z' ])/.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s)
export const count = (n: number, one: string, more = `${one}s`) => `${n} ${n === 1 ? one : more}`
export const clock = (m: SwitchDate) => (m.day ? null : HM.format(new Date(m.at * 1000)))

// `3 Jan`, with its year once that is not plain.
export const plainDay = (m: SwitchDate, now: number) =>
  `${shortDate(m.at)}${Math.abs(m.at - now) > 180 * DAY ? ` ${YEAR.format(new Date(m.at * 1000))}` : ''}`

// `Today`, `Tomorrow`, `Sun 10 Jan`: the day in the owner's calendar.
export function dayWord(m: SwitchDate, now: number): string {
  const n = dayNo(m.at) - dayNo(now)
  if (n === 0) return 'Today'
  if (n === 1) return 'Tomorrow'
  return `${WD.format(new Date(m.at * 1000))} ${plainDay(m, now)}`
}
const inText = (m: SwitchDate, now: number) => dayWord(m, now).replace(/^T(oday|omorrow)/, 't$1')
// `today, 14:00`, `Sun 10 Jan, 14:00`, `tomorrow`.
export const whenText = (m: SwitchDate, now: number) => [inText(m, now), clock(m)].filter(Boolean).join(', ')
export const readText = (at: number, now: number) => whenText({ at }, now)

// How long ago a date passed; a day passes at its end.
export function ago(m: SwitchDate, now: number): string {
  if (m.day) return dayNo(now) - dayNo(m.at) === 1 ? 'yesterday' : `${dayNo(now) - dayNo(m.at)} days ago`
  const h = Math.floor((now - m.at) / 3600)
  return h < 1 ? 'less than an hour ago' : h < 48 ? `${count(h, 'hour')} ago` : `${Math.floor(h / 24)} days ago`
}

const aQuestion = (s: string | null | undefined) => /\bquestion\b|\bask/i.test(s ?? '')
export const noWord = (b: SwitchBrief) => (aQuestion(b.next_is) ? 'no question came yet' : 'nothing came yet')

// What is wrong with a switch, in plain words; empty when nothing is.
export function problems(r: SwitchRow, now: number): string[] {
  const still = r.group === 'stopped' ? 'stopped' : 'off'
  return [
    r.late && r.due && `${!r.yours ? 'The date passed' : aQuestion(r.next_is) ? 'You should have had a question' : 'You should have heard'} ${ago(r.due, now)}`,
    r.forgotten ? (r.task_closed ? 'Forgotten, and its task is closed' : 'Forgotten') : r.task_closed && `Its task is closed, but this is still ${still}`,
  ].filter((x): x is string => Boolean(x))
}

export const forWhom = (t: NonNullable<SwitchRow['test']>) => (t.share === 100 ? `All ${t.of}` : `${t.share}% of ${t.of}`)
export const sinceText = (m: SwitchDate, now: number) => (dayNo(m.at) === dayNo(now) ? 'today' : plainDay(m, now))

// The red words under a count.
export function redWord(s: Switches, group: 'off' | 'testing' | 'starts' | 'stopped'): string | null {
  const n = s.red[group]
  if (!n) return null
  if (group === 'off') return n === s.forgotten ? `${n} forgotten` : count(n, 'needs a look', 'need a look')
  return group === 'stopped' ? count(n, 'needs a look', 'need a look') : count(n, 'date passed', 'dates passed')
}

// Whether any list of the project was ever read, so that its counts mean something.
export const known = (s: Switches) => s.lists.some((l) => l.read_at !== null)
// The lists whose last good state is shown because the newest could not be read, or did not come.
export const failed = (s: Switches) => s.lists.filter((l) => l.state === 'failed')
export const sentence = (s: string) => (/[.!?]$/.test(s) ? s : `${s}.`)

// What an agent needs to work on a switch: the only place, with the details, where its setting is named.
export function forAgent(r: SwitchRow): string {
  return [`${r.key} (${r.repo}, now ${r.on ? 'on' : 'off'}): ${sentence(r.name)} ${sentence(r.what)}`, r.cleanup && `Decided: ${sentence(r.cleanup)}`,
    r.group === 'cleanup' && r.next && `Wait: ${sentence(r.next_is ?? 'It is checked first')} ${sentence([plainDay(r.next, r.next.at), clock(r.next)].filter(Boolean).join(', '))}`,
    r.careful && `CAREFUL: ${sentence(r.careful)}`, r.pull && `Pull request #${r.pull}.`, r.task && `Task ${r.task.key}.`].filter(Boolean).join(' ')
}

// The next thing he gets over all projects, leaving out a list that may be old.
export function firstYours(projects: NotLiveProject[]): { project: NotLiveProject; brief: SwitchBrief } | null {
  const all = projects.flatMap((project) => (project.switches?.yours && !failed(project.switches).length ? [{ project, brief: project.switches.yours }] : []))
  return all.sort((a, b) => a.brief.at.at - b.brief.at.at)[0] ?? null
}
export const allOverdue = (projects: NotLiveProject[]) =>
  projects.flatMap((project) => (project.switches && !failed(project.switches).length ? project.switches.overdue.map((brief) => ({ project, brief })) : []))
    .sort((a, b) => a.brief.at.at - b.brief.at.at)

export const switchHref = (project: string, id?: string) =>
  `#/not-live?project=${encodeURIComponent(project)}${id ? `&switch=${encodeURIComponent(id)}` : ''}`
export function switchInHash(hash: string): string | null {
  const m = /[?&]switch=([^&]*)/.exec(hash)
  try {
    return m ? decodeURIComponent(m[1]) : null
  } catch {
    return null
  }
}
