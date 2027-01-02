// Task page F (docs/design-task-page-f.md): the brief's words, worked out from the task and its links only.
// Every rule here is pure, and none makes text up: a field the task lacks gives null or a plain empty state.
import { askedInWords } from './openAsks'
import { codeName } from './decisionCopy'
import { rowLine } from './activityRow'
import { isCardAnswerRow } from './cardAnswer'
import { isNudge } from './nudge'
import { formatAge, NOBODY_TOOK, NOT_STARTED, nowSeconds } from './format'
import { followUpOf, pendingNext, runnerName, SENT_TAG } from './pendingSend'
import type { ActivityRow, AgentState, TaskDetailResponse, TaskLink, TaskPending, TaskWait } from './types'
import { waitBooked, waitWhen } from './waitLabel'

const STAGE: Record<string, string> = {
  todo: 'Todo', in_progress: 'In progress', blocked: 'In progress', waiting: 'Waiting', review: 'Review', done: 'Done', canceled: 'Canceled',
}

// The stage word on the brief's header line, from the derived status.
export function stageWord(status: string, flags: string[]): string {
  if (status === 'review' && flags.includes('merged_not_live')) return 'Review · waits for release'
  return STAGE[status] ?? status.replaceAll('_', ' ')
}

export type PrTone = 'live' | 'merged' | 'you' | 'checks' | 'agent' | 'draft'
export interface PrTag { word: string; tone: PrTone }

// The bar's and the list's order.
export const PR_TONES: PrTone[] = ['live', 'merged', 'you', 'checks', 'agent', 'draft']

// A merged PR that only changes docs or tests (#46): nothing waits for a release, so it counts as live.
export const nothingToRelease = (l: { change_scope?: string | null }) =>
  l.change_scope === 'docs' || l.change_scope === 'tests' || l.change_scope === 'docs_tests'

// What keeps an open PR from a merge (loopboard#105), as its tag.
const NEEDS: Record<string, string> = { conflict: 'Conflict', checks_failed: 'Checks failed', changes_requested: 'Changes requested', on_hold: 'On hold' }

// A PR's tag, first match wins; null for anything that is not a PR, and for a PR closed without a merge. `sent`: his
// Merge, Close or Send back still with the agent (loopboard#57); an open PR one is about reads `Merge sent` (neutral)
// in place of "Your review", whatever was asked since: the question shows on the Merge panel, not on the PR.
export function prTag(l: TaskLink, sent: TaskPending[] = []): PrTag | null {
  if (l.kind !== 'change' || l.category === 'canceled') return null
  if (l.merged_at && l.live_at) return { word: nothingToRelease(l) ? 'Merged, nothing to release' : 'Live', tone: 'live' }
  if (l.merged_at) return { word: 'Merged, not live', tone: 'merged' }
  const p = sent.find((s) => s.pr === l.ref)
  if (p) return { word: SENT_TAG[p.kind], tone: 'draft' }
  if (l.merge_state === 'on_hold') return { word: NEEDS.on_hold, tone: 'draft' } // he put it on hold: not his review
  if (l.category === 'in_progress') return { word: 'Draft', tone: 'draft' }
  const w = l.waiting_on ?? ''
  if (w.startsWith('human:')) return { word: 'Your review', tone: 'you' }
  if (w === 'source:CI') return { word: 'Checks', tone: 'checks' }
  const need = NEEDS[l.merge_state ?? '']
  if (w.startsWith('agent:')) return { word: need ?? 'Agent fixing', tone: 'agent' }
  // An open PR the source names no waiter for: a plain word, never a guessed owner.
  return { word: need ?? 'Open', tone: 'draft' }
}

export interface PrBar { segments: PrTone[]; label: string }

// One segment per listed PR in tag order, and the count on its right; null without PRs.
export function prBar(links: TaskLink[], sent: TaskPending[] = []): PrBar | null {
  const tones = links.map((l) => prTag(l, sent)).filter((t): t is PrTag => t !== null).map((t) => t.tone)
  if (!tones.length) return null
  const segments = [...tones].sort((a, b) => PR_TONES.indexOf(a) - PR_TONES.indexOf(b))
  const n = tones.length
  const live = tones.filter((t) => t === 'live').length
  const open = tones.some((t) => t !== 'live' && t !== 'merged')
  return { segments, label: open ? `${live} of ${n} PRs live` : `${n} of ${n} merged · ${live} live` }
}

const STUB = /^(Created|Migrated) from\b/

// What the task is: its goal, else a description that is not the auto stub, else null (muted "No goal yet").
export function whatOf(t: Pick<TaskDetailResponse, 'goal' | 'description'>): string | null {
  const goal = t.goal?.trim()
  if (goal) return goal
  const d = t.description?.trim()
  return d && !STUB.test(d) ? d : null
}

const CLOSED = new Set(['done', 'canceled'])
const newestFirst = (a: TaskLink, b: TaskLink) => b.last_activity_at - a.last_activity_at
const isAgentLink = (l: TaskLink) => !!l.agent
const isOpen = (l: TaskLink) => !CLOSED.has(l.category) && !l.live_at

// The agent's own words for now: the newest open agent link's next step, else the derived reason.
export function nowOf(t: Pick<TaskDetailResponse, 'reason'>, links: TaskLink[]): string {
  const own = links.filter((l) => isAgentLink(l) && isOpen(l) && l.next_step?.trim()).sort(newestFirst)[0]
  return own ? own.next_step!.trim() : t.reason
}

export type NextWho = 'you' | 'owner' | 'agent' | 'waiting' | 'source' | 'release' | 'nobody'
export interface Next { who: NextWho; name: string; text: string }

const afterColon = (w: string) => w.slice(w.indexOf(':') + 1)

// A Merge, Close or Send back already with the agent (loopboard#57) answers the review question the page computed,
// so its runner holds the next step; a question asked in words still waits on him.
export const pendingHoldsNext = (t: Pick<TaskDetailResponse, 'ask'>, pending: TaskPending | null): pending is TaskPending =>
  !!pending && !!t.ask?.auto && t.ask.ask_kind === 'review'

// What an agent that has the task did with it so far, when nothing shows it running (loopboard#133): whether it has
// started, from the links alone. Work of a source that never shows its agents (no `agent`) is only known as started.
function agentHas(t: { status?: string }, links: TaskLink[]): string {
  const open = links.filter(isOpen)
  if (open.some((l) => isAgentLink(l) && l.category === 'blocked')) return 'has it, but it is blocked'
  if (open.some((l) => l.kind === 'work' && !isAgentLink(l) && l.category === 'in_progress')) return 'has started it'
  if (open.some((l) => l.kind === 'change' && !l.merged_at)) return 'has it, its pull request is open'
  const started = links.some((l) => l.kind !== 'request' && l.kind !== 'question' && l.category !== 'todo' && l.category !== 'backlog' && l.category !== 'canceled')
  return started || (t.status !== undefined && t.status !== 'todo') ? 'has it, but nothing runs now' : 'has it, not started yet'
}

// Who has the next step and what it is, first match wins (design § Pinned copy, Next).
export function nextOf(t: Pick<TaskDetailResponse, 'ask' | 'flags' | 'waiting_on' | 'decision_ask' | 'open_asks' | 'not_started' | 'pr_need' | 'waits_for' | 'optional'> & { status?: string; wait?: TaskWait | null },
  links: TaskLink[], pending: TaskPending | null = null, now = nowSeconds()): Next {
  const ask = t.ask
  // Several open asks, each with its own card below (loopboard#58): name them all, oldest first, not only the newest.
  const open = (t.open_asks ?? []).filter((a) => !a.optional)
  if (open.length > 1 && !pendingHoldsNext(t, pending)) {
    // Two cards on one Paperclip issue go by the issue's name, so it is said once.
    const codes = [...new Set(open.map((a) => codeName(a.reply_code, a.decision?.answer_at)).filter(Boolean))]
    const list = codes.length > 3 ? `${codes.slice(0, 2).join(', ')} and ${codes.length - 2} more` : codes.join(', ')
    return { who: 'you', name: 'You', text: `answer ${list} below` }
  }
  if (pendingHoldsNext(t, pending)) {
    // The agent asked him something after it (its follow-up, loopboard#57 part 2): the Actions panel asks it.
    const asked = followUpOf(pending, t.decision_ask)
    const codes = pending.follow_ups?.length ? pending.follow_ups.map((f) => f.code).join(', ') : asked?.reply_code
    if (asked) return { who: 'you', name: 'You', text: `answer ${codes} in Actions below` }
    return { who: 'agent', name: runnerName(pending.runner), text: pendingNext(pending) }
  }
  // His question comes after other work (loopboard#105): nothing for him until that is done.
  if (t.waits_for?.length) {
    return { who: 'source', name: 'Later', text: `Your question waits for ${t.waits_for.map((w) => `${w.key} (${w.summary})`).join(', ')}` }
  }
  if (t.optional || ask?.optional) {
    return { who: 'source', name: 'Later', text: ask?.reply_code ? `Optional: answer ${codeName(ask.reply_code, ask.decision?.answer_at)} below if you want to` : 'Optional question, nothing waits for it' }
  }
  if (ask && ask.ask_kind !== 'release') {
    if (askedInWords(ask)) return { who: 'you', name: 'You', text: 'answer the question below' }
    if (ask.reply_code) return { who: 'you', name: 'You', text: `answer ${codeName(ask.reply_code, ask.decision?.answer_at)} below` }
    return { who: 'you', name: 'You', text: ask.question ?? 'No question recorded' }
  }
  if (ask?.ask_kind === 'release' || t.flags.includes('merged_not_live')) {
    return { who: 'release', name: 'Waits for the release', text: '' }
  }
  const w = t.waiting_on ?? ''
  // Nothing runs and its work waits (#7, loopboard#133): whoever its waiter is, the wait is what comes next.
  if (t.wait) return { who: 'waiting', name: 'Waiting', text: waitWhen(t.wait, now, w.startsWith('agent:') ? afterColon(w) : null) }
  if (w.startsWith('agent:')) {
    // "is working on it" only when a link shows a run; with none, it claims no work. An item parked on its source is no run.
    const runs = links.filter((l) => isAgentLink(l) && l.category === 'in_progress' && !/^(source|human):/.test(l.waiting_on ?? '')).sort(newestFirst)
    const said = runs.find((l) => l.next_step?.trim())
    const text = said ? said.next_step!.trim() : runs.length ? 'is working on it' : agentHas(t, links)
    return { who: 'agent', name: afterColon(w), text }
  }
  if (w.startsWith('source:') && t.pr_need) return { who: 'source', name: afterColon(w), text: t.pr_need }
  if (w.startsWith('source:')) return { who: 'source', name: afterColon(w), text: `Waiting on ${afterColon(w)}` }
  // A stored human waiter with no question of its own: grey, the board's own words (format.ts quietWait).
  if (w.startsWith('human:')) return { who: 'owner', name: 'You', text: 'nothing to answer' }
  return t.not_started ? { who: 'nobody', name: NOT_STARTED, text: NOBODY_TOOK } : { who: 'nobody', name: 'Nobody', text: '' }
}

// How long ago, in words a person reads: `just now`, `1 minute ago`, `5 hours ago`, `3 days ago`.
export function agoWords(seconds: number): string {
  const s = Math.max(0, seconds)
  const n = (v: number, unit: string) => `${v} ${unit}${v === 1 ? '' : 's'} ago`
  if (s < 60) return 'just now'
  if (s < 3600) return n(Math.floor(s / 60), 'minute')
  if (s < 86400) return n(Math.floor(s / 3600), 'hour')
  return n(Math.floor(s / 86400), 'day')
}

export interface LastLine { at: number | null; text: string; plain: boolean }

// The brief's Last (issue #29): the row the Worker picked as the newest that says where the work stands (`last` in
// the task read; worker/src/loopboard/reads.py `_says_where_it_stands`), in the activity's own one-line wording.
// When that row only says the work opened or stalled, or there is none, Last says so plainly (`plain`), with its age.
export function lastOf(last: ActivityRow | null | undefined, createdAt: number | null | undefined, repos = 1,
  agent?: string, now = nowSeconds(), said?: Set<string>): LastLine {
  if (!last) {
    return { at: null, text: createdAt ? `No progress since it was created, ${agoWords(now - createdAt)}` : 'No progress yet',
      plain: true }
  }
  if (last.type === 'event' && last.kind === 'item.created') {
    return { at: last.at, text: `No progress since it opened, ${agoWords(now - last.at)}`, plain: true }
  }
  if (last.type === 'event' && last.kind === 'stall.started') {
    return { at: last.at, text: `Stalled since ${shortTime(last.at, now)}`, plain: true }
  }
  const r = rowLine(last, { repos, agent, said })
  // A runner's line reads `<who>: <text>` (design § Part A); so does a nudge row someone wrote (You, the agent).
  const who = last.type === 'progress' || ((isNudge(last) || isCardAnswerRow(last)) && r.tag)
  return { at: last.at, text: who ? `${r.tag}: ${r.line}` : r.line, plain: false }
}

const WIB_DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', year: 'numeric', month: 'numeric', day: 'numeric' })
const WIB_HM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', hour: '2-digit', minute: '2-digit', hour12: false })
const WIB_DM = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short' })

// A log time in WIB: `HH:MM` today, `D Mon` on another day.
export function shortTime(at: number, now = Math.floor(Date.now() / 1000)): string {
  const d = new Date(at * 1000)
  return WIB_DAY.format(d) === WIB_DAY.format(new Date(now * 1000)) ? WIB_HM.format(d) : WIB_DM.format(d)
}

// The links-only marker (slice 1: `running`, `not_running`; `at` is the link's last activity) or the heartbeat's
// (slice 4: `working`, `quiet`, `not_working`; `at` is the newest beat, null for a quiet run that never beat).
export type Marker =
  | { state: 'running'; agent: string | null; at: number }
  | { state: 'not_running'; agent: string | null; at: number }
  | { state: 'working'; agent: string | null; at: number | null; note: string | null }
  | { state: 'quiet'; agent: string | null; at: number | null; note: string | null }
  | { state: 'not_working'; agent: string | null; at: number | null; note: string | null; idle?: boolean }
  // A scheduled wait (#7): a check is booked or just due, so the task waits rather than having stopped.
  | { state: 'waiting'; agent: string | null; at: number | null }

// A run whose newest beat is at most this old is working. Mirrors BEAT_FRESH_SECONDS in
// worker/src/loopboard/heartbeat.py (worker/tests/test_heartbeat.py::test_web_and_worker_share_the_threshold).
export const BEAT_FRESH_SECONDS = 3600

const agentOf = (l: TaskLink): string | null => {
  for (const w of [l.waiting_on, l.owner]) if (w?.startsWith('agent:')) return afterColon(w)
  return null
}

// The Worker's heartbeat state when the task's agent links carry a beat (a working beat that ages past the threshold
// on a page left open reads quiet); without it, the links-only rule: Running when an agent link is in
// progress, Not running when such links exist but none runs, null when the task has none.
export function agentMarker(links: TaskLink[], state?: AgentState | null, now = nowSeconds()): Marker | null {
  if (state) {
    if (state.state === 'working' && now - state.beat_at > BEAT_FRESH_SECONDS) {
      return { state: 'quiet', agent: state.agent, at: state.beat_at, note: null }
    }
    if (state.state === 'not_working' && state.idle) {
      return { state: 'not_working', agent: state.agent, at: state.beat_at, note: null, idle: true }
    }
    return { state: state.state, agent: state.agent, at: state.beat_at, note: state.state === 'working' ? state.note : null }
  }
  const agents = links.filter(isAgentLink).sort(newestFirst)
  if (!agents.length) return null
  const running = agents.find((l) => l.category === 'in_progress')
  if (running) return { state: 'running', agent: agentOf(running) ?? agents.map(agentOf).find(Boolean) ?? null, at: running.last_activity_at }
  return { state: 'not_running', agent: agents.map(agentOf).find(Boolean) ?? null, at: agents[0].last_activity_at }
}

// A beat's age as the mockups write it: `now`, `2 min`, `2 h`, `1 h 40 m`, `3 d`.
export function beatAge(seconds: number): string {
  const s = Math.max(0, seconds)
  if (s < 60) return 'now'
  if (s < 3600) return `${Math.floor(s / 60)} min`
  if (s < 48 * 3600) {
    const h = Math.floor(s / 3600)
    const m = Math.floor((s % 3600) / 60)
    return m ? `${h} h ${m} m` : `${h} h`
  }
  return `${Math.floor(s / 86400)} d`
}

// The marker's word: Running / Not running (links only), or Working / Quiet <age> / Not working (the heartbeat).
export function markerWord(marker: Marker, now = nowSeconds()): string {
  switch (marker.state) {
    case 'running': return 'Running'
    case 'not_running': return 'Not running'
    case 'working': return 'Working'
    case 'quiet': return `Quiet ${marker.at === null ? 'no beat' : beatAge(now - marker.at)}`
    case 'not_working': return 'Not working'
    case 'waiting': return 'Waiting'
  }
}

// Now and Next when the heartbeat says the agent is idle or quiet (GitHub issue #28, the owner's pick: "Now and Next
// follow the marker"), else null and the brief keeps its usual words. Only while the task waits on its agent (Next
// names it): a question for the owner, the release or a source wait keep their own words.
export function beatWords(marker: Marker | null, next: Next, now = nowSeconds()): { now: string; next: string } | null {
  if (!marker || next.who !== 'agent') return null
  const agent = marker.agent ?? 'The agent'
  if (marker.state === 'not_working' && marker.idle) {
    return { now: `${agent} is idle, waiting for its next instruction`, next: 'is idle until its next instruction' }
  }
  if (marker.state !== 'quiet') return null
  if (marker.at === null) return { now: `${agent} has sent no beat yet`, next: 'may be stuck: no beat yet' }
  const age = beatAge(now - marker.at)
  return { now: `${agent} has been silent for ${age}`, next: `may be stuck: no beat for ${age}` }
}

const who = (agent: string | null, text: string) => (agent ? `${agent} · ${text}` : `${text.charAt(0).toUpperCase()}${text.slice(1)}`)

// The small line under the PR bar: `<agent> · last activity <age> ago`, or `<agent> stopped · last activity <time>`;
// with the heartbeat, `<agent> · beat 2 min ago · "<note>"`, `<agent> · last beat 2 h ago`, or
// `<agent> stopped · last beat <time>`, or `<agent> idle · last beat <time>` for a run waiting at its prompt (#27).
export function markerNote(marker: Marker | null, now = nowSeconds()): string | null {
  if (!marker || marker.state === 'waiting') return null
  if (marker.state === 'working' || marker.state === 'quiet' || marker.state === 'not_working') {
    if (marker.at === null) return who(marker.agent, 'no beat yet')
    if (marker.state === 'not_working') {
      const when = `last beat ${shortTime(marker.at, now)}`
      const word = marker.idle ? 'idle' : 'stopped'
      return marker.agent ? `${marker.agent} ${word} · ${when}` : `${word.charAt(0).toUpperCase()}${word.slice(1)} · ${when}`
    }
    const age = beatAge(now - marker.at)
    const ago = age === 'now' ? 'just now' : `${age} ago`
    if (marker.state === 'quiet') return who(marker.agent, `last beat ${ago}`)
    return who(marker.agent, `beat ${ago}`) + (marker.note ? ` · \u201c${marker.note}\u201d` : '')
  }
  if (marker.state === 'running') {
    const age = formatAge(now - marker.at)
    const when = `last activity ${age === 'now' ? 'just now' : `${age} ago`}`
    return marker.agent ? `${marker.agent} · ${when}` : `${when.charAt(0).toUpperCase()}${when.slice(1)}`
  }
  const when = `last activity ${shortTime(marker.at, now)}`
  return marker.agent ? `${marker.agent} stopped · ${when}` : `Stopped · ${when}`
}

// The marker while a check is booked or just due (#7): Waiting stands in for Not working or the links-only Running /
// Not running, since the task waits on its source rather than having stopped. A working or quiet run keeps its own.
// A task with a wait has no active run (the Worker drops the wait while one runs), so the links-only Running there
// is the waiting item itself: with no check booked it reads Not running.
export function waitMarker(marker: Marker | null, wait: TaskWait | undefined | null, now = nowSeconds(), status?: string): Marker | null {
  if (!wait) return marker
  // A task whose status is Waiting says the same here, also with nothing booked; an overdue one stopped.
  if (status === 'waiting' && wait.state !== 'overdue') return { state: 'waiting', agent: marker?.agent ?? null, at: wait.until }
  const linksOnly = marker?.state === 'running' || marker?.state === 'not_running'
  if (!waitBooked(wait, now)) {
    return marker?.state === 'running' ? { state: 'not_running', agent: marker.agent, at: marker.at } : marker
  }
  if (marker && !linksOnly && marker.state !== 'not_working') return marker
  return { state: 'waiting', agent: marker?.agent ?? null, at: wait.until ?? null }
}

// Now of a task that waits: Next says what it waits for.
export const NOTHING_RUNS = 'Nothing is running'
