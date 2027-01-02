import { expect, it } from 'vitest'
import { BEAT_FRESH_SECONDS, agentMarker, beatAge, beatWords, lastOf, nextOf, nowOf, prBar, prTag, shortTime, stageWord, whatOf } from './brief'
import { asServed } from './test/asServed'
import type { ActivityRow, TaskDetailResponse, TaskLink } from './types'

const link = (id: number, source: string, extra: Partial<TaskLink> = {}): TaskLink => asServed({
  id, ref: `${source}:${id}`, source, external_id: `acme/app#${id}`, title: `Link ${id}`, url: null, status_category: 'review',
  category: 'review', owner: null, waiting_on: null, last_activity_at: 100, merged_at: null, live_at: null, stalled: false,
  next_step: null, ...extra,
} as TaskLink)

const task = (extra: Partial<TaskDetailResponse> = {}) => ({
  goal: null, description: 'What it is.', reason: 'In progress: a linked item is running', waiting_on: null, flags: [],
  ask: null, ...extra,
}) as unknown as TaskDetailResponse

it('test_stage_words', () => {
  expect(stageWord('todo', [])).toBe('Todo')
  expect(stageWord('in_progress', [])).toBe('In progress')
  expect(stageWord('blocked', [])).toBe('In progress')
  expect(stageWord('review', [])).toBe('Review')
  expect(stageWord('review', ['merged_not_live'])).toBe('Review · waits for release')
  expect(stageWord('done', [])).toBe('Done')
  expect(stageWord('canceled', [])).toBe('Canceled')
})

it('test_pr_tags_first_match_wins', () => {
  expect(prTag(link(1, 'github', { merged_at: 5, live_at: 6, waiting_on: 'human:owner' }))).toEqual({ word: 'Live', tone: 'live' })
  expect(prTag(link(2, 'github', { merged_at: 5, waiting_on: 'human:owner' }))).toEqual({ word: 'Merged, not live', tone: 'merged' })
  // #46: a merged PR that only changes docs or tests has nothing to release
  expect(prTag(link(9, 'github', { merged_at: 5, live_at: 5, change_scope: 'docs' })))
    .toEqual({ word: 'Merged, nothing to release', tone: 'live' })
  expect(prTag(link(3, 'github', { category: 'in_progress', waiting_on: 'agent:bot' }))).toEqual({ word: 'Draft', tone: 'draft' })
  expect(prTag(link(4, 'github', { waiting_on: 'human:owner' }))).toEqual({ word: 'Your review', tone: 'you' })
  expect(prTag(link(5, 'github', { waiting_on: 'source:CI' }))).toEqual({ word: 'Checks', tone: 'checks' })
  expect(prTag(link(6, 'github', { waiting_on: 'agent:bot' }))).toEqual({ word: 'Agent fixing', tone: 'agent' })
  // An open PR nobody waits on gets a plain grey word, never a made-up owner.
  expect(prTag(link(7, 'github', { waiting_on: null }))).toEqual({ word: 'Open', tone: 'draft' })
  // Only PRs get tags.
  expect(prTag(link(8, 'kanban', { waiting_on: 'human:owner' }))).toBeNull()
  expect(prTag(link(9, 'github-issues', { waiting_on: 'human:owner' }))).toBeNull()
})

it('test_closed_pr_is_not_listed', () => {
  expect(prTag(link(1, 'github', { category: 'canceled', status_category: 'canceled' }))).toBeNull()
  expect(prBar([link(1, 'github', { category: 'canceled' })])).toBeNull()
})

// loopboard#57: his Merge, Close or Send back still with the agent tags that open PR neutrally; the count is unchanged.
it('test_a_pr_he_sent_reads_merge_sent_not_your_review', () => {
  const sent = (kind: 'merge' | 'close' | 'send_back', pr: string) => ({ kind, state: 'delivered' as const, runner: 'hermes', at: 1, pr })
  const mine = link(4, 'github', { waiting_on: 'human:owner' })
  expect(prTag(mine, [sent('merge', 'github:4')])).toEqual({ word: 'Merge sent', tone: 'draft' })
  expect(prTag(mine, [sent('close', 'github:4')])).toEqual({ word: 'Close sent', tone: 'draft' })
  expect(prTag(mine, [sent('send_back', 'github:4')])).toEqual({ word: 'Sent back', tone: 'draft' })
  expect(prTag(mine, [sent('merge', 'github:5')])).toEqual({ word: 'Your review', tone: 'you' }) // another PR's send
  // merged since: the merge happened, the tag follows the PR
  expect(prTag(link(4, 'github', { merged_at: 5 }), [sent('merge', 'github:4')])).toEqual({ word: 'Merged, not live', tone: 'merged' })
  expect(prBar([mine], [sent('merge', 'github:4')])).toEqual({ segments: ['draft'], label: '0 of 1 PRs live' })
})

it('test_pr_bar_labels_open_and_all_merged', () => {
  expect(prBar([])).toBeNull()
  expect(prBar([link(1, 'kanban')])).toBeNull()
  const open = [
    link(1, 'github', { waiting_on: 'agent:bot' }), link(2, 'github', { merged_at: 5, live_at: 6 }),
    link(3, 'github', { waiting_on: 'human:owner' }), link(4, 'github', { merged_at: 5, live_at: 6 }),
    link(5, 'github', { waiting_on: 'source:CI' }), link(6, 'github', { category: 'canceled' }),
  ]
  expect(prBar(open)).toEqual({ segments: ['live', 'live', 'you', 'checks', 'agent'], label: '2 of 5 PRs live' })
  const merged = [link(1, 'github', { merged_at: 5 }), link(2, 'github', { merged_at: 5, live_at: 6 }), link(3, 'github', { merged_at: 5 })]
  expect(prBar(merged)).toEqual({ segments: ['live', 'merged', 'merged'], label: '3 of 3 merged · 1 live' })
})

it('test_what_skips_created_from_stub', () => {
  expect(whatOf(task({ goal: '  Ship the reader. ', description: 'Long text.' }))).toBe('Ship the reader.')
  expect(whatOf(task({ goal: null, description: 'The reader reads PDFs.' }))).toBe('The reader reads PDFs.')
  expect(whatOf(task({ goal: '', description: 'Created from a Kanban card.' }))).toBeNull()
  expect(whatOf(task({ goal: null, description: 'Migrated from item 12.' }))).toBeNull()
  expect(whatOf(task({ goal: null, description: '  ' }))).toBeNull()
})

it('test_now_prefers_agent_next_step_then_reason', () => {
  const t = task({ reason: 'In progress: a linked item is running' })
  expect(nowOf(t, [])).toBe('In progress: a linked item is running')
  const links = [
    link(1, 'orca', { category: 'in_progress', next_step: 'Older words', last_activity_at: 100 }),
    link(2, 'kanban', { category: 'in_progress', next_step: 'Newest words', last_activity_at: 300 }),
    link(3, 'kanban', { category: 'done', next_step: 'A done card', last_activity_at: 900 }),
    link(4, 'github', { category: 'review', next_step: 'Not an agent', last_activity_at: 999 }),
    link(5, 'orca', { category: 'in_progress', next_step: '  ', last_activity_at: 950 }),
  ]
  expect(nowOf(t, links)).toBe('Newest words')
  expect(nowOf(t, [links[2], links[3]])).toBe('In progress: a linked item is running')
})

it('test_next_order', () => {
  const ask = (extra: Record<string, unknown>) => ({ ask_kind: 'decide', question: 'Ship it?', answer_how: null, reply_code: null,
    auto: false, missing_question: false, ...extra })
  const running = [link(1, 'orca', { category: 'in_progress', next_step: 'finish the walk', last_activity_at: 50 })]
  // 1. an open question with a reply code
  expect(nextOf(task({ ask: ask({ reply_code: 'D-7' }) as never, waiting_on: 'human:owner' }), running))
    .toEqual({ who: 'you', name: 'You', text: 'answer D-7 below' })
  // 2. another human ask: its question
  expect(nextOf(task({ ask: ask({}) as never, waiting_on: 'human:owner' }), [])).toEqual({ who: 'you', name: 'You', text: 'Ship it?' })
  // 3. the release, by its ask or by the flag; never amber
  expect(nextOf(task({ ask: ask({ ask_kind: 'release', reply_code: 'D-8' }) as never }), []))
    .toEqual({ who: 'release', name: 'Waits for the release', text: '' })
  expect(nextOf(task({ flags: ['merged_not_live'], waiting_on: 'human:owner' }), []))
    .toEqual({ who: 'release', name: 'Waits for the release', text: '' })
  // 4. an agent: the running link's next step, else a plain line that claims no work the links don't show
  expect(nextOf(task({ waiting_on: 'agent:bot' }), running)).toEqual({ who: 'agent', name: 'bot', text: 'finish the walk' })
  const quiet = [link(1, 'orca', { category: 'in_progress', next_step: null })]
  expect(nextOf(task({ waiting_on: 'agent:bot' }), quiet)).toEqual({ who: 'agent', name: 'bot', text: 'is working on it' })
  expect(nextOf(task({ status: 'todo', waiting_on: 'agent:bot' }), [])).toEqual({ who: 'agent', name: 'bot', text: 'has it, not started yet' })
  // 5. a source
  expect(nextOf(task({ waiting_on: 'source:CI' }), [])).toEqual({ who: 'source', name: 'CI', text: 'Waiting on CI' })
  // A stored human waiter with nothing to answer is grey: amber needs a question of its own.
  expect(nextOf(task({ waiting_on: 'human:owner' }), [])).toEqual({ who: 'owner', name: 'You', text: 'nothing to answer' })
  // 6. nobody
  expect(nextOf(task({ waiting_on: null }), [])).toEqual({ who: 'nobody', name: 'Nobody', text: '' })
})

// loopboard#133: a task that only waits says so whoever its waiter is, and "is working on it" needs something that runs.
it('test_next_of_a_task_that_waits', () => {
  const now = Date.UTC(2027, 0, 2, 5) / 1000 // Sat 2 Jan, 12:00 WIB
  const wait = { what: 'The fix is live; the count is ready on Monday', until: Date.UTC(2027, 0, 4, 2) / 1000, event: null, state: 'booked' as const, agent: 'bot' }
  const parked = [link(1, 'orca', { category: 'in_progress', waiting_on: 'source:orca', next_step: wait.what })]
  const next = (extra: Record<string, unknown>, links = parked) => nextOf(task(extra as never), links, null, now)
  for (const waiting_on of ['agent:bot', 'source:orca', 'human:owner', null]) {
    expect(next({ waiting_on, wait })).toEqual({ who: 'waiting', name: 'Waiting', text: 'next check Mon 09:00, then Bot picks it up' })
  }
  // an older server names no agent: the task's own waiter stands in
  expect(next({ waiting_on: 'agent:coder', wait: { ...wait, agent: undefined } }).text).toBe('next check Mon 09:00, then Coder picks it up')
  expect(next({ waiting_on: 'agent:bot', wait: { ...wait, until: now - 9 * 3600, state: 'overdue' } }).text)
    .toBe('check was due 03:00 today, Bot has not picked it up yet')
  expect(next({ waiting_on: 'agent:bot', wait: { ...wait, until: null, state: 'none' } }).text).toBe('nothing scheduled, Bot has it')
  // his question, the release and a PR to merge go first, as before
  const ask = { ask_kind: 'decide', question: 'Q?', answer_how: null, reply_code: 'D-7', auto: false, missing_question: false }
  expect(next({ waiting_on: 'agent:bot', wait, ask }).text).toBe('answer D-7 below')
  expect(next({ waiting_on: 'agent:bot', wait, flags: ['merged_not_live'] }).who).toBe('release')
  // a parked item whose wait never came is no run either
  expect(next({ waiting_on: 'agent:bot' }).text).toBe('has it, but nothing runs now')
})

it('test_next_says_whether_the_agent_has_started', () => {
  const has = (status: TaskDetailResponse['status'], links: ReturnType<typeof link>[]) => nextOf(task({ status, waiting_on: 'agent:bot' }), links).text
  expect(has('todo', [link(1, 'kanban', { category: 'todo' })])).toBe('has it, not started yet')
  expect(has('in_progress', [])).toBe('has it, but nothing runs now')
  expect(has('todo', [link(1, 'orca', { category: 'done' })])).toBe('has it, but nothing runs now')
  expect(has('in_progress', [link(1, 'kanban', { category: 'blocked' })])).toBe('has it, but it is blocked')
  expect(has('review', [link(1, 'github')])).toBe('has it, its pull request is open')
  // a source that never shows whether its agents run
  expect(has('in_progress', [link(1, 'paperclip', { category: 'in_progress' })])).toBe('has started it')
})

it('test_next_names_every_open_ask_when_there_are_several', () => {
  // loopboard#58: each open ask has its own card below, so Next names them all, oldest first, not only the newest
  const a = (code: string) => ({ ask_kind: 'decide', question: 'Q?', answer_how: null, reply_code: code, auto: false,
    missing_question: false })
  const t = (codes: string[]) => task({ ask: a(codes[codes.length - 1]) as never, open_asks: codes.map(a) as never,
    waiting_on: 'agent:bot' })
  expect(nextOf(t(['D-11', 'D-19']), []).text).toBe('answer D-11, D-19 below')
  expect(nextOf(t(['D-11', 'D-12', 'D-13']), []).text).toBe('answer D-11, D-12, D-13 below')
  expect(nextOf(t(['D-11', 'D-12', 'D-13', 'D-19']), []).text).toBe('answer D-11, D-12 and 2 more below')
  // one open ask reads as before
  expect(nextOf(t(['D-19']), []).text).toBe('answer D-19 below')
})

// Issue #29: Last is the row the Worker picked (the newest that says where the work stands), in the activity's own
// one-line wording; when that row only says the work opened or stalled, or there is none, Last says so plainly.
it('test_last_uses_activity_wording', () => {
  const status = { type: 'event', id: 2, at: 300, actor: 'owner', via: 'api', kind: 'task.status_changed',
    payload: { from: 'todo', to: 'review' } } as ActivityRow
  expect(lastOf(status, 1, 1)).toEqual({ at: 300, text: 'Status: todo → review', plain: false })
  const item = { type: 'event', id: 4, at: 400, actor: 'github-sync-1', via: 'ingest', kind: 'item.updated',
    payload: { merged_at: { from: null, to: 400 } }, item: { kind: 'change', source: 'github', title: 'Reader v2', url: null, external_id: 'acme/app#5' } } as ActivityRow
  // The same one-line wording as the activity rows.
  expect(lastOf(item, 1)!.text).toBe('PR #5 merged · Reader v2')
  expect(lastOf(item, 1, 2)!.text).toBe('PR acme/app#5 merged · Reader v2')
  const line = { type: 'progress', id: 1, at: 150, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment', text: 'Tests pass.',
    source: 'orca', external_id: '7', item: null } as ActivityRow
  expect(lastOf(line, 1)).toEqual({ at: 150, text: 'Bot: Tests pass.', plain: false })
})

it('test_last_says_plainly_when_nothing_moved', () => {
  const now = Date.UTC(2026, 11, 15, 10, 0) / 1000  // 15 Dec, 17:00 WIB
  const day = 86400
  const opened = (at: number) => ({ type: 'event', id: 5, at, actor: 'github-issues-sync-1', via: 'ingest', kind: 'item.created',
    payload: {}, item: { kind: 'request', source: 'github-issues', title: 'Cards get text', url: null, external_id: 'o/r#8' } }) as ActivityRow
  expect(lastOf(opened(now - 3 * day - 600), 1, 1, undefined, now)).toEqual(
    { at: now - 3 * day - 600, text: 'No progress since it opened, 3 days ago', plain: true })
  expect(lastOf(opened(now - day), 1, 1, undefined, now)!.text).toBe('No progress since it opened, 1 day ago')
  expect(lastOf(opened(now - 5 * 3600), 1, 1, undefined, now)!.text).toBe('No progress since it opened, 5 hours ago')
  expect(lastOf(opened(now - 60), 1, 1, undefined, now)!.text).toBe('No progress since it opened, 1 minute ago')
  expect(lastOf(opened(now - 20), 1, 1, undefined, now)!.text).toBe('No progress since it opened, just now')
  const stalled = (at: number) => ({ type: 'event', id: 6, at, actor: 'cron', via: 'cron', kind: 'stall.started',
    payload: { stalled_since: at } }) as ActivityRow
  expect(lastOf(stalled(Date.UTC(2026, 10, 20, 4, 0) / 1000), 1, 1, undefined, now)).toEqual(
    { at: Date.UTC(2026, 10, 20, 4, 0) / 1000, text: 'Stalled since 20 Nov', plain: true })
  expect(lastOf(stalled(now - 3600), 1, 1, undefined, now)!.text).toBe('Stalled since 16:00')
  // No row that says where the work stands: the task's own age, or no age when the task has none.
  expect(lastOf(null, now - 2 * day, 1, undefined, now)).toEqual(
    { at: null, text: 'No progress since it was created, 2 days ago', plain: true })
  expect(lastOf(undefined, null, 1, undefined, now)).toEqual({ at: null, text: 'No progress yet', plain: true })
})

it('test_short_time_today_and_older', () => {
  const now = Date.UTC(2026, 11, 14, 10, 0) / 1000  // 17:00 WIB
  expect(shortTime(now - 3600, now)).toBe('16:00')
  expect(shortTime(now - 3 * 86400, now)).toBe('11 Dec')
})

it('test_agent_marker_running_not_running_none', () => {
  expect(agentMarker([link(1, 'github'), link(2, 'github-issues'), link(3, 'paperclip', { category: 'in_progress' })])).toBeNull()
  expect(agentMarker([link(1, 'orca', { category: 'in_progress', owner: 'agent:bot', last_activity_at: 70 }), link(2, 'kanban', { category: 'done' })]))
    .toEqual({ state: 'running', agent: 'bot', at: 70 })
  expect(agentMarker([link(1, 'kanban', { category: 'done', waiting_on: null, owner: 'agent:coder', last_activity_at: 40 }),
    link(2, 'orca', { category: 'todo', owner: null, last_activity_at: 90 })]))
    .toEqual({ state: 'not_running', agent: 'coder', at: 90 })
  expect(agentMarker([link(1, 'kanban', { category: 'todo', owner: null, waiting_on: null, last_activity_at: 40 })]))
    .toEqual({ state: 'not_running', agent: null, at: 40 })
})

// Slice 4: the Worker's agent_state, when the task's agent links carry a beat, wins over the links-only rule.
it('test_agent_marker_reads_agent_state', () => {
  const links = [link(1, 'kanban', { category: 'in_progress', waiting_on: 'agent:bot', last_activity_at: 70 })]
  const now = 10_000
  expect(agentMarker(links, { state: 'working', agent: 'bot', beat_at: now - 120, note: 'gates running' }, now))
    .toEqual({ state: 'working', agent: 'bot', at: now - 120, note: 'gates running' })
  expect(agentMarker(links, { state: 'quiet', agent: 'bot', beat_at: now - 7200 }, now))
    .toEqual({ state: 'quiet', agent: 'bot', at: now - 7200, note: null })
  expect(agentMarker(links, { state: 'quiet', agent: 'bot', beat_at: null }, now))
    .toEqual({ state: 'quiet', agent: 'bot', at: null, note: null })
  expect(agentMarker(links, { state: 'not_working', agent: 'bot', beat_at: 40 }, now))
    .toEqual({ state: 'not_working', agent: 'bot', at: 40, note: null })
  // #27: an idle run says so; a stopped one carries no idle key
  expect(agentMarker(links, { state: 'not_working', agent: 'bot', beat_at: 40, idle: true }, now))
    .toEqual({ state: 'not_working', agent: 'bot', at: 40, note: null, idle: true })
  // absent (no beat stored, send_beat off): exactly the slice-1 rule
  expect(agentMarker(links, undefined, now)).toEqual({ state: 'running', agent: 'bot', at: 70 })
  expect(agentMarker(links, null, now)).toEqual({ state: 'running', agent: 'bot', at: 70 })
})

it('test_working_turns_quiet_on_a_page_left_open', () => {
  const s = { state: 'working' as const, agent: 'bot', beat_at: 1000, note: 'x' }
  expect(agentMarker([], s, 1000 + BEAT_FRESH_SECONDS)!.state).toBe('working')
  expect(agentMarker([], s, 1001 + BEAT_FRESH_SECONDS)).toEqual({ state: 'quiet', agent: 'bot', at: 1000, note: null })
})

it('test_now_and_next_follow_the_marker_when_idle_or_quiet', () => {
  // #28: on a task that waits on its agent, an idle or quiet marker words Now and Next; anything else keeps today's.
  const now = 20_000
  const agentNext = { who: 'agent' as const, name: 'coder', text: 'is working on it' }
  const idle = { state: 'not_working' as const, agent: 'coder', at: now - 7200, note: null, idle: true }
  expect(beatWords(idle, agentNext, now))
    .toEqual({ now: 'coder is idle, waiting for its next instruction', next: 'is idle until its next instruction' })
  expect(beatWords({ ...idle, agent: null }, agentNext, now)!.now).toBe('The agent is idle, waiting for its next instruction')
  const quiet = { state: 'quiet' as const, agent: 'coder', at: now - 7200, note: null }
  expect(beatWords(quiet, agentNext, now))
    .toEqual({ now: 'coder has been silent for 2 h', next: 'may be stuck: no beat for 2 h' })
  expect(beatWords({ ...quiet, at: now - 6000 }, agentNext, now)!.now).toBe('coder has been silent for 1 h 40 m')
  expect(beatWords({ ...quiet, agent: null }, agentNext, now)!.now).toBe('The agent has been silent for 2 h')
  // a run that never beat: silent with no beat yet
  expect(beatWords({ ...quiet, at: null }, agentNext, now))
    .toEqual({ now: 'coder has sent no beat yet', next: 'may be stuck: no beat yet' })
  // working, stopped, the links-only markers and no marker at all: today's words
  expect(beatWords({ state: 'working', agent: 'coder', at: now - 60, note: 'x' }, agentNext, now)).toBeNull()
  expect(beatWords({ ...idle, idle: undefined }, agentNext, now)).toBeNull()
  expect(beatWords({ state: 'running', agent: 'coder', at: now - 60 }, agentNext, now)).toBeNull()
  expect(beatWords(null, agentNext, now)).toBeNull()
  // the marker never overrides a question for the owner, the release or a source wait
  for (const next of [{ who: 'you' as const, name: 'You', text: 'answer D-12 below' },
    { who: 'release' as const, name: 'Waits for the release', text: '' },
    { who: 'source' as const, name: 'orca', text: 'Waiting on orca' }, { who: 'owner' as const, name: 'You', text: 'nothing to answer' }]) {
    expect(beatWords(idle, next, now)).toBeNull()
    expect(beatWords(quiet, next, now)).toBeNull()
  }
})

it('test_beat_age_words', () => {
  expect(beatAge(30)).toBe('now')
  expect(beatAge(120)).toBe('2 min')
  expect(beatAge(7200)).toBe('2 h')
  expect(beatAge(6000)).toBe('1 h 40 m')
  expect(beatAge(3 * 86400)).toBe('3 d')
})

it('test_last_is_newest_progress_line', () => {
  const line = { type: 'progress', id: 2, at: 300, item_id: 3, ref: 'e2', by: 'helper', kind: 'comment',
    text: 'Reel scheduled for Thursday 20:00.', source: 'orca', external_id: '188', item: null } as ActivityRow
  // `<who>: <text>`, the runner's first sentence as written. Sync and clean-up rows never get here: the Worker only
  // picks a row that says where the work stands (worker/tests/test_last.py).
  expect(lastOf(line, null)).toEqual({ at: 300, text: 'Helper: Reel scheduled for Thursday 20:00.', plain: false })
})

it('test_last_names_who_wrote_a_nudge_row', () => {
  const msg = { kind: 'comment', text: 'Use the short copy.', runner: 'orca', delivered_at: 200, acted_at: 300, reply: 'Done.' }
  const sent = { type: 'event', id: 1, at: 100, actor: 'owner@example.com', via: 'api', kind: 'task.message_queued',
    payload: { kind: 'comment', message: 9, runner: 'orca', target: 'orca:bot#3' }, message: msg } as ActivityRow
  const acted = { ...sent, id: 3, at: 300, actor: 'orca-runner', kind: 'task.message_acted',
    payload: { message: 9, evidence: 'replied', reply: 'Done.' } } as ActivityRow
  expect(lastOf(sent, null).text).toBe('You: Nudge · Use the short copy.')
  expect(lastOf(acted, null, 1, 'Bot')).toEqual({ at: 300, text: 'Bot: Acted · Done.', plain: false })
})

it('test_a_paperclip_card_goes_by_its_issue_not_its_internal_code', () => {
  const card = (code: string) => ({ reply_code: code, ask_kind: 'decide', question: 'Merge it?',
    decision: { answer_at: { source: 'paperclip', ref: 'OPS-1', url: null } } })
  const next = (extra: object) => nextOf(task(extra as never), []).text
  expect(next({ ask: card('pc:0a1b2c3d') })).toBe('answer Paperclip OPS-1 below')
  expect(next({ open_asks: [card('pc:0a1b2c3d'), card('pc:9f8e7d6c')] })).toBe('answer Paperclip OPS-1 below')
  expect(next({ open_asks: [{ reply_code: 'D-5' }, card('pc:9f8e7d6c')] })).toBe('answer D-5, Paperclip OPS-1 below')
})

// loopboard#105: a pull request nobody can merge yet says what it needs, in the same colours as the card's bar.
it('test_pr_tag_names_what_keeps_it_from_a_merge', () => {
  const words = (w: string, m: TaskLink['merge_state']) => prTag(link(1, 'github', { waiting_on: w, merge_state: m }))
  expect(words('source:github', 'conflict')).toEqual({ word: 'Conflict', tone: 'draft' })
  expect(words('source:github', 'checks_failed')).toEqual({ word: 'Checks failed', tone: 'draft' })
  expect(words('agent:coder', 'changes_requested')).toEqual({ word: 'Changes requested', tone: 'agent' })
  expect(words('human:owner', 'ready')).toEqual({ word: 'Your review', tone: 'you' })
})

it('test_next_names_what_the_pull_request_needs_and_what_a_question_waits_for', () => {
  expect(nextOf(task({ waiting_on: 'source:github', pr_need: 'PR #7 has a failed check' }), []))
    .toEqual({ who: 'source', name: 'github', text: 'PR #7 has a failed check' })
  const held = task({ waiting_on: 'human:owner', waits_for: [{ key: 'DEMO-1', summary: 'Playtest' }] })
  expect(nextOf(held, [])).toEqual({ who: 'source', name: 'Later', text: 'Your question waits for DEMO-1 (Playtest)' })
})

it('test_an_optional_question_is_nobodys_next_step', () => {
  const ask = { reply_code: 'D-5', ask_kind: 'later', question: 'Rounder corners?', optional: true }
  expect(nextOf(task({ optional: true, ask } as never), []))
    .toEqual({ who: 'source', name: 'Later', text: 'Optional: answer D-5 below if you want to' })
  // Beside a required one only that one is named; beside work its agent keeps the next step.
  expect(nextOf(task({ ask: { reply_code: 'D-6', ask_kind: 'decide' }, open_asks: [ask, { reply_code: 'D-6' }] } as never), []).text).toBe('answer D-6 below')
  expect(nextOf(task({ waiting_on: 'agent:coder', ask: null, open_asks: [ask] } as never), []).who).toBe('agent')
})
