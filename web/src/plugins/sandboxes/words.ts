// The Sandboxes report (docs/plugins.md) and what the page says about it. Everything in it is text from outside.
import { sinceTime } from '../../sources'

export type Part = 'agents' | 'ci' | 'paperclip'
export interface Row { title?: string; by?: string; since: string; record?: { source: string; id: string }; url?: string }
export interface Running extends Row { part: Part; machine: string; state: 'working' | 'idle' }
export interface WaitingAgent extends Row { level: 'live' | 'pr' | 'new' | 'draft' }
export interface Machine { name: string; open: boolean; closed_why?: string; places?: number; parts: Part[] }
export interface Count { made_at: string; started: number; typical_minutes?: number; longest_minutes?: number }
export interface SandboxReport {
  read: { part: Part; ok: boolean; last_good_at?: string }[]
  machines: Machine[]
  running: Running[]
  waiting: { agents: WaitingAgent[]; ci: Row[] }
  today: { agents?: Count; ci?: Count }
}

export const LEVEL: Record<WaitingAgent['level'], string> = { live: 'Live fix', pr: 'Pull request', new: 'New work', draft: 'Draft' }
const PARTS: Part[] = ['agents', 'ci', 'paperclip']

export const seconds = (iso: string): number => Math.floor(Date.parse(iso) / 1000)
// No break inside `2 h 30 min`.
const NB = '\u00a0'
export function span(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes))
  if (m < 60) return `${m}${NB}min`
  if (m < 48 * 60) return `${Math.floor(m / 60)}${NB}h${NB}${String(m % 60).padStart(2, '0')}${NB}min`
  return `${Math.floor(m / 1440)}${NB}days`
}
export const minutesFrom = (since: string, at: number): number => (at - seconds(since)) / 60
export const count = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`
const list = (words: string[]): string => words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`

// A web address, or null for anything else: only http(s) becomes a link.
export function webAddress(url: string | undefined): string | null {
  if (!url) return null
  try {
    return ['http:', 'https:'].includes(new URL(url).protocol) ? url : null
  } catch {
    return null
  }
}

// A part that could not be read keeps its last good entries in the report. They are neither shown nor counted.
export interface Missing { part: Part; since: string | null } // null: never read yet
export interface View {
  missing: Missing[]
  work: Running[] // oldest first
  idle: Running[]
  agents: WaitingAgent[] | null // null: not known
  ci: Row[] | null
}

export function view(r: SandboxReport): View {
  const missing: Missing[] = []
  for (const part of PARTS) {
    const read = r.read.find((x) => x.part === part)
    if (!read?.ok) missing.push({ part, since: read?.last_good_at ?? null })
  }
  const ok = (p: Part) => !missing.some((m) => m.part === p)
  const known = r.running.filter((x) => ok(x.part))
  return {
    missing,
    work: known.filter((x) => x.state === 'working').sort((a, b) => seconds(a.since) - seconds(b.since)),
    idle: known.filter((x) => x.state === 'idle'),
    agents: ok('agents') ? r.waiting.agents : null,
    ci: ok('ci') ? r.waiting.ci : null,
  }
}

// `since 20:50`, or that it was never read.
const lost = (subject: string, plural: boolean, m: Missing, now: number): string =>
  m.since === null ? `${subject} ${plural ? 'have' : 'has'} not been read yet` : `${subject} could not be read since ${sinceTime(seconds(m.since), now)}`

const RUNNING: Record<Part, [jobs: string, subject: string, plural: boolean]> = {
  agents: ['agent jobs', 'the agent sandboxes', true],
  ci: ['CI jobs', 'CI', false],
  paperclip: ['Paperclip jobs', 'Paperclip', false],
}
export function runningMissing(m: Missing, now: number): string {
  const [jobs, subject, plural] = RUNNING[m.part]
  return `Running ${jobs} are not shown: ${lost(subject, plural, m, now)}.`
}
export function waitingMissing(m: Missing, now: number): string {
  return m.part === 'agents' ? `${lost("The agents' list", false, m, now)}. Tasks may wait that are not shown.`
    : `${lost('The CI list', false, m, now)}. Jobs may wait that are not shown.`
}

const NAMES: Record<Part, string> = { agents: 'The agent sandboxes', ci: 'CI', paperclip: 'Paperclip' }
// The red end of the first line.
export function missingLine(missing: Missing[], old: boolean): string[] {
  const say = (ms: Missing[], one: string, many: string) => {
    if (!ms.length) return []
    const plural = ms.length > 1 || ms[0].part === 'agents'
    return [`${list(ms.map((m) => NAMES[m.part]))} ${plural ? many : one}, so ${plural ? 'their' : 'its'} jobs are missing here.`]
  }
  const cant = old ? 'could not be read' : "can't be read"
  return [...say(missing.filter((m) => m.since !== null), cant, cant),
    ...say(missing.filter((m) => m.since === null), 'has not been read yet', 'have not been read yet')]
}

const jobsOn = (m: Machine, v: View) => v.work.filter((r) => r.machine === m.name).length
const known = (m: Machine, v: View) => !v.missing.some((x) => m.parts.includes(x.part))
const isFree = (m: Machine, v: View) => m.open && m.places !== 0 && known(m, v) && jobsOn(m, v) === 0

export function machineState(m: Machine, v: View): string {
  const n = jobsOn(m, v)
  const least = known(m, v) ? '' : 'At least '
  if (n) return least + (m.open && m.places ? `${n} of ${m.places} in use` : count(n, 'job', 'jobs'))
  return !known(m, v) ? 'Not known' : isFree(m, v) ? 'Free' : 'No job'
}

export function machineNote(m: Machine, v: View): string {
  const why = m.closed_why?.replace(/\.$/, '')
  const kept = v.idle.filter((r) => r.machine === m.name).length
  return [m.open ? 'Open to agents' : 'Closed to agents', ...(!m.open && why ? [why] : []),
    ...(kept ? [`${count(kept, 'finished sandbox is', 'finished sandboxes are')} kept to use again`] : [])].join('. ')
}

// The first line, without its red end. It says nothing of a part that could not be read, and never that nothing runs or
// waits while one is missing.
export function summary(r: SandboxReport, v: View, madeAt: number, old: boolean): string {
  const out: string[] = []
  const n = v.work.length
  if (n) out.push(`${count(n, 'job', 'jobs')} ${old ? 'ran' : n === 1 ? 'runs now' : 'run now'}.`)
  else if (!v.missing.length) out.push(old ? 'No job ran.' : 'No job runs now.')
  const agents = v.agents?.length ?? 0
  const ci = v.ci?.length ?? 0
  const waits = agents + ci
  if (waits) {
    const who = list([...(agents ? [count(agents, 'agent task', 'agent tasks')] : []), ...(ci ? [count(ci, 'CI job', 'CI jobs')] : [])])
    const longest = span(Math.max(...[...(v.agents ?? []), ...(v.ci ?? [])].map((x) => minutesFrom(x.since, madeAt))))
    out.push(old ? `${who} waited.` : waits === 1 ? `${who} waits, for ${longest}.` : `${who} wait; the longest for ${longest}.`)
  } else if (!v.missing.length) out.push(old ? 'Nothing waited.' : 'Nothing waits.')
  else {
    if (v.agents) out.push(old ? 'No agent waited.' : 'No agent waits.')
    if (v.ci) out.push(old ? 'No CI job waited.' : 'No CI job waits.')
  }
  const free = r.machines.filter((m) => isFree(m, v)).map((m) => m.name)
  if (free.length && !old) out.push(`${list(free)} ${free.length === 1 ? 'is' : 'are'} free for agents.`)
  return out.join(' ')
}

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' })
const day = (at: number) => DAY.format(new Date(at * 1000))
const clock = (at: number) => sinceTime(at, at)
export const waitsTitle = (madeAt: number, now: number): string =>
  day(madeAt) === day(now) ? `Waits today until ${clock(madeAt)}` : `Waits on ${day(madeAt)} until ${clock(madeAt)}`
// `until 21:00` under a row that was counted earlier than the report was made.
export const countedUntil = (c: Count, madeAt: number): string | null =>
  Math.floor(seconds(c.made_at) / 60) === Math.floor(madeAt / 60) ? null : `until ${sinceTime(seconds(c.made_at), madeAt)}`
