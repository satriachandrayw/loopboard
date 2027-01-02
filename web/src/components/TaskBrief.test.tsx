import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import Panel from './Panel'
import TaskBrief from './TaskBrief'
import { asServed } from '../test/asServed'
import type { ActivityRow, TaskDetailResponse, TaskLink } from '../types'

afterEach(cleanup)

const link = (id: number, source: string, extra: Partial<TaskLink> = {}): TaskLink => asServed({
  id, ref: `${source}:acme/app#${id}`, source, external_id: `acme/app#${id}`, title: `Link ${id}`, url: null,
  status_category: 'review', category: 'review', owner: null, waiting_on: null, last_activity_at: 100, merged_at: null,
  live_at: null, stalled: false, next_step: null, ...extra,
} as TaskLink)

const task = (extra: Partial<TaskDetailResponse> = {}) => ({
  key: 'DEMO-41', status: 'in_progress', goal: 'Read each ruling into structured data.', description: 'Long.',
  reason: 'In progress: a linked item is running', waiting_on: 'agent:bot', flags: [], ask: null, links: [], ...extra,
}) as unknown as TaskDetailResponse

const status = { type: 'event', id: 1, at: 100, actor: 'owner', via: 'api', kind: 'task.status_changed',
  payload: { from: 'todo', to: 'in_progress' } } as ActivityRow
const rowsOf = (el: HTMLElement) => [...el.querySelectorAll('.brief-row > dt')].map((d) => d.textContent)

it('test_panel_heading_inside_and_same_class', () => {
  const { container } = render(<><Panel title="Pull requests" aside="2 of 3 PRs live"><p>body</p></Panel>
    <Panel title="Waiting on you" tone="you"><p>q</p></Panel></>)
  const panels = [...container.querySelectorAll('section')]
  expect(panels.map((p) => p.className.split(' ')[0])).toEqual(['panel', 'panel'])
  for (const p of panels) expect(p.firstElementChild!.className).toBe('panel-h')
  expect(within(panels[0]).getByRole('heading', { level: 2 }).textContent).toBe('Pull requests')
  expect(panels[0].querySelector('.panel-h .panel-aside')!.textContent).toBe('2 of 3 PRs live')
  expect(panels[1].className).toBe('panel panel-you')
})

it('test_brief_shows_four_rows_and_stage', () => {
  const links = [
    link(1, 'orca', { category: 'in_progress', owner: 'agent:bot', next_step: 'Night walk running at 20 per job.' }),
    link(2, 'github', { merged_at: 5, live_at: 6 }), link(3, 'github', { waiting_on: 'source:CI' }),
  ]
  render(<TaskBrief task={task({ links, last: status })} now={200} />)
  const brief = screen.getByRole('region', { name: 'Brief' })
  expect(brief.querySelector('.panel-h h2')!.textContent).toBe('In progress')
  expect(rowsOf(brief)).toEqual(['What', 'Now', 'Next', 'Last'])
  const dd = (name: string) => [...brief.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === name)!
    .querySelector('dd')!
  expect(dd('What').textContent).toBe('Read each ruling into structured data.')
  expect(dd('Now').querySelector('.brief-now')!.textContent).toBe('Night walk running at 20 per job.')
  expect(dd('Now').querySelectorAll('.prbar .prseg')).toHaveLength(2)
  expect(dd('Now').querySelector('.prbar-label')!.textContent).toBe('1 of 2 PRs live')
  expect(dd('Now').querySelector('.marker-note')!.textContent).toBe('bot · last activity 1m ago')
  expect(dd('Next').textContent).toBe('bot is working on it')
  expect(dd('Next').querySelector('.npill')!.textContent).toBe('bot')
  expect(dd('Last').textContent).toMatch(/ · Status: todo → in progress$/)
  expect(brief.querySelector('.panel-h .marker')!.textContent).toBe('Running')
})

it('test_brief_marker_follows_the_heartbeat', () => {
  // Slice 4: with the Worker's agent_state the header reads Working / Quiet / Not working and the note says the beat.
  const links = [link(1, 'kanban', { category: 'in_progress', waiting_on: 'agent:bot', last_activity_at: 100 })]
  const now = 20_000
  const { rerender } = render(<TaskBrief task={task({ links, agent_state: { state: 'working', agent: 'bot', beat_at: now - 120,
    note: 'walk 12 of 20 cases' } })} now={now} />)
  const brief = () => screen.getByRole('region', { name: 'Brief' })
  expect(brief().querySelector('.panel-h .marker')!.textContent).toBe('Working')
  expect(brief().querySelector('.marker-note')!.textContent).toBe('bot · beat 2 min ago · \u201cwalk 12 of 20 cases\u201d')
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'quiet', agent: 'bot', beat_at: now - 7200 } })} now={now} />)
  expect(brief().querySelector('.panel-h .marker')!.textContent).toBe('Quiet 2 h')
  expect(brief().querySelector('.panel-h .marker')!.className).toBe('marker quiet')
  expect(brief().querySelector('.marker-note')!.textContent).toBe('bot · last beat 2 h ago')
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'not_working', agent: 'bot', beat_at: now - 7200 } })} now={now} />)
  expect(brief().querySelector('.panel-h .marker')!.textContent).toBe('Not working')
  expect(brief().querySelector('.marker-note')!.textContent).toMatch(/^bot stopped · last beat /)
  // #27: a worker idle at its prompt reads Not working with an idle note, not stopped
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'not_working', agent: 'bot', beat_at: now - 7200, idle: true } })} now={now} />)
  expect(brief().querySelector('.panel-h .marker')!.textContent).toBe('Not working')
  expect(brief().querySelector('.marker-note')!.textContent).toMatch(/^bot idle · last beat /)
})

it('test_brief_now_and_next_follow_the_marker', () => {
  // #28: an idle or quiet agent's Now and Next say so; working and no beat read exactly as before; a question for the
  // owner keeps its words.
  const links = [link(1, 'orca', { category: 'in_progress', waiting_on: 'agent:bot', last_activity_at: 100,
    next_step: 'Worker bot running: Build the card form' })]
  const now = 20_000
  const brief = () => screen.getByRole('region', { name: 'Brief' })
  const line = (name: string) => [...brief().querySelectorAll('.brief-row')]
    .find((r) => r.querySelector('dt')!.textContent === name)!.querySelector('dd')!
  const nowLine = () => line('Now').querySelector('.brief-now')!.textContent
  const nextLine = () => [line('Next').querySelector('.npill')!.textContent, line('Next').querySelector('.next-text')?.textContent]
  // no beat: today's words
  const { rerender } = render(<TaskBrief task={task({ links })} now={now} />)
  expect([nowLine(), ...nextLine()]).toEqual(['Worker bot running: Build the card form', 'bot', 'is working on it'])
  // working: today's words
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'working', agent: 'bot', beat_at: now - 120, note: null } })} now={now} />)
  expect([nowLine(), ...nextLine()]).toEqual(['Worker bot running: Build the card form', 'bot', 'is working on it'])
  // idle
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'not_working', agent: 'bot', beat_at: now - 7200, idle: true } })} now={now} />)
  expect([nowLine(), ...nextLine()])
    .toEqual(['bot is idle, waiting for its next instruction', 'bot', 'is idle until its next instruction'])
  // quiet
  rerender(<TaskBrief task={task({ links, agent_state: { state: 'quiet', agent: 'bot', beat_at: now - 7200 } })} now={now} />)
  expect([nowLine(), ...nextLine()]).toEqual(['bot has been silent for 2 h', 'bot', 'may be stuck: no beat for 2 h'])
  // no own words on the link: the derived reason gives way the same
  rerender(<TaskBrief task={task({ links: [{ ...links[0], next_step: null }],
    agent_state: { state: 'quiet', agent: 'bot', beat_at: now - 7200 } })} now={now} />)
  expect(nowLine()).toBe('bot has been silent for 2 h')
  // a question for the owner keeps its words, idle or quiet
  const ask = { ask_kind: 'decide' as const, question: 'Merge it?', answer_how: null, reply_code: 'D-7', auto: false,
    missing_question: false }
  for (const agent_state of [{ state: 'not_working' as const, agent: 'bot', beat_at: now - 7200, idle: true },
    { state: 'quiet' as const, agent: 'bot', beat_at: now - 7200 }]) {
    rerender(<TaskBrief task={task({ links, waiting_on: 'human:owner', ask, agent_state })} now={now} />)
    expect([nowLine(), ...nextLine()]).toEqual(['Worker bot running: Build the card form', 'You', 'answer D-7 below'])
  }
})

it('test_brief_empty_states_say_so_without_inventing', () => {
  render(<TaskBrief task={task({ goal: null, description: 'Created from a Kanban card.', waiting_on: null, status: 'todo',
    reason: 'Moved by hand' })} now={200} />)
  const brief = screen.getByRole('region', { name: 'Brief' })
  expect(brief.querySelector('.panel-h h2')!.textContent).toBe('Todo')
  expect(within(brief).getByText('No goal yet')).toBeTruthy()
  expect(within(brief).getByText('Moved by hand')).toBeTruthy()
  expect(within(brief).getByText('Nobody')).toBeTruthy()
  expect(within(brief).getByText('No progress yet')).toBeTruthy()
  expect(brief.querySelector('.prbar')).toBeNull()
  expect(brief.querySelector('.marker')).toBeNull()
})

it('test_long_what_is_cut_then_shows_all', async () => {
  const goal = 'word '.repeat(80).trim()
  render(<TaskBrief task={task({ goal })} now={200} />)
  const what = document.querySelector('.brief-what')!
  expect(what.textContent!.startsWith(`${goal.slice(0, 280).trimEnd()}…`)).toBe(true)
  expect(what.textContent).not.toContain(goal)
  await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
  expect(what.textContent).toContain(goal)
})

it('test_release_next_is_grey_with_note', () => {
  const links = [link(2, 'github', { merged_at: 5, waiting_on: 'human:owner' }), link(3, 'github', { merged_at: 5, live_at: 6 })]
  const { container } = render(<TaskBrief task={task({ status: 'review', flags: ['merged_not_live'], waiting_on: 'human:owner',
    links, ask: { ask_kind: 'release', question: 'Release?', answer_how: null, reply_code: 'D-9', auto: true, missing_question: false } })} now={200} />)
  const brief = screen.getByRole('region', { name: 'Brief' })
  expect(brief.querySelector('.panel-h h2')!.textContent).toBe('Review · waits for release')
  const next = [...brief.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === 'Next')!
  expect(next.querySelector('.npill')!.textContent).toBe('Waits for the release')
  expect(next.querySelector('.npill')!.className).toContain('tone-release')
  expect(within(next as HTMLElement).getByText('Asked once in Needs you, for all merged work')).toBeTruthy()
  expect(brief.querySelector('.prbar-label')!.textContent).toBe('2 of 2 merged · 1 live')
  // Amber is for a question waiting on you only: nothing in the brief uses it here.
  expect(container.querySelectorAll('.tone-you, .panel-you, .wait-human')).toHaveLength(0)
})

it('test_question_next_is_amber_you', () => {
  render(<TaskBrief task={task({ waiting_on: 'human:owner', ask: { ask_kind: 'decide', question: 'Merge it?', answer_how: null,
    reply_code: 'D-7', auto: false, missing_question: false } })} now={200} />)
  const pill = document.querySelector('.brief .npill')!
  expect(pill.textContent).toBe('You')
  expect(pill.className).toContain('tone-you')
  expect(pill.parentElement!.textContent).toBe('You answer D-7 below')
})

it('test_last_is_one_line_with_the_full_text_as_title', async () => {
  const text = 'Keep the night walk at 20 cases per job, but skip any court whose list page has not changed since the last walk.'
  const sent = [{ type: 'event', id: 9, at: 150, actor: 'owner@example.com', via: 'api', kind: 'task.message_queued',
    payload: { kind: 'revise', runner: 'orca', message: 2 }, message: { kind: 'revise', text } }] as ActivityRow[]
  render(<TaskBrief task={task({ last: sent[0] })} now={200} />)
  const last = document.querySelector('.brief-last')!
  expect(last.textContent).toMatch(new RegExp(` · ${text}$`))
  expect(last.getAttribute('title')).toBe(last.textContent)
  const css = (await import('../screens/taskDetail.css?raw')).default.replace(/\s+/g, ' ')
  const rule = /\.brief-last \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(rule).toMatch(/white-space: nowrap/)
  expect(rule).toMatch(/text-overflow: ellipsis/)
})

it('test_last_takes_two_lines_when_narrow_with_the_full_text_on_tap', async () => {
  const text = 'The 4 carousels for 23–28 Dec are queued, and the 3 Reels are with the video maker; Tue 22 comes to you by Sun 20 evening.'
  const line = [{ type: 'progress', id: 1, at: 150, item_id: 3, ref: 'e1', by: 'bot', kind: 'comment', text,
    source: 'orca', external_id: '7', item: null }] as ActivityRow[]
  render(<TaskBrief task={task({ last: line[0] })} now={200} narrow />)
  const last = document.querySelector('.brief-last')!
  // Narrow: up to two lines, the whole line still the title; a tap shows all of it, a second tap folds it again.
  expect(last.className).toBe('brief-last two')
  expect(last.textContent).toMatch(new RegExp(` · Bot: ${text}$`))
  expect(last.getAttribute('title')).toBe(last.textContent)
  expect(last.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(last)
  expect(last.getAttribute('aria-expanded')).toBe('true')
  await userEvent.click(last)
  expect(last.getAttribute('aria-expanded')).toBe('false')
  const css = (await import('../screens/taskDetail.css?raw')).default.replace(/\s+/g, ' ')
  const two = /\.brief-last\.two \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(two).toMatch(/white-space: normal/)
  expect(two).toMatch(/-webkit-line-clamp: 2/)
  expect(two).toMatch(/line-clamp: 2/)
  const open = /\.brief-last\.two\[aria-expanded="true"\] \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(open).toMatch(/-webkit-line-clamp: unset/)
  // Activity rows stay one line at every width.
  const act = /\.act-line \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(act).toMatch(/white-space: nowrap/)
  expect(act).toMatch(/text-overflow: ellipsis/)
})

it('test_last_stays_one_line_when_wide', () => {
  render(<TaskBrief task={task({ last: status })} now={200} />)
  const last = document.querySelector('.brief-last')!
  expect(last.className).toBe('brief-last')
  expect(last.tagName).toBe('SPAN')
  expect(last.hasAttribute('aria-expanded')).toBe(false)
})

// Issue #29: when nothing moved, Last says so in plain words, muted, with no time in front.
it('test_last_says_plainly_when_nothing_moved', async () => {
  const now = Date.UTC(2026, 11, 15, 10, 0) / 1000
  const opened = { type: 'event', id: 5, at: now - 3 * 86400, actor: 'github-issues-sync-1', via: 'ingest', kind: 'item.created',
    payload: {}, item: { source: 'github-issues', title: 'Cards get text', url: null, external_id: 'o/r#8' } } as ActivityRow
  const { rerender } = render(<TaskBrief task={task({ last: opened })} now={now} />)
  const last = () => document.querySelector('.brief-last')!
  expect(last().textContent).toBe('No progress since it opened, 3 days ago')
  expect(last().className).toBe('brief-last td-muted')
  expect(last().getAttribute('title')).toBe('No progress since it opened, 3 days ago')
  const stalled = { type: 'event', id: 6, at: Date.UTC(2026, 10, 20, 4, 0) / 1000, actor: 'cron', via: 'cron',
    kind: 'stall.started', payload: {} } as ActivityRow
  rerender(<TaskBrief task={task({ last: stalled })} now={now} />)
  expect(last().textContent).toBe('Stalled since 20 Nov')
  rerender(<TaskBrief task={task({ last: null, created_at: now - 2 * 86400 })} now={now} />)
  expect(last().textContent).toBe('No progress since it was created, 2 days ago')
  // Narrow, it keeps the two-line button like any Last.
  rerender(<TaskBrief task={task({ last: null, created_at: now - 2 * 86400 })} now={now} narrow />)
  expect(last().className).toBe('brief-last two td-muted')
  // The phone's button sets `color: inherit`; the muted colour must win over it there too.
  const css = (await import('../screens/taskDetail.css?raw')).default.replace(/\s+/g, ' ')
  expect(/\.brief-last\.two\.td-muted \{([^}]*)\}/.exec(css)?.[1] ?? '').toMatch(/color: var\(--mute\)/)
})

// loopboard#133: an agent as waiter, the item parked until Monday. Next says so, with all of the note.
it('test_a_waiting_task_says_so_whoever_its_waiter_is', () => {
  const now = Date.UTC(2027, 0, 2, 5) / 1000 // Sat 2 Jan, 12:00 WIB
  const what = 'The fix is live; the count of paid orders is ready on Monday 4 January, then I compare it with December and close this, and if the two differ by more than a tenth I ask the bank'
  const wait = { what, until: Date.UTC(2027, 0, 4, 2) / 1000, event: null, state: 'booked' as const, agent: 'bot' }
  const links = [link(1, 'orca', { category: 'in_progress', waiting_on: 'source:orca', next_step: what })]
  const { container, rerender } = render(<TaskBrief task={task({ links, wait })} now={now} />)
  const row = (n: string) => [...container.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === n)!.querySelector('dd')!
  expect(row('Next').textContent).toBe(`Waiting next check Mon 09:00, then Bot picks it upBot says: ${what}`)
  expect(row('Now').textContent).toBe('Nothing is running')
  expect(container.textContent).not.toContain('is working on it')
  // a release keeps its words, and the wait stands beside them
  rerender(<TaskBrief task={task({ links, wait, flags: ['merged_not_live'] })} now={now} />)
  expect(row('Next').querySelector('.npill')!.textContent).toBe('Waits for the release')
  expect(row('Next').textContent).toContain('next check Mon 09:00, then Bot picks it up')
})

// loopboard#134: the status says Waiting, so the marker beside it does not say it again; an overdue one says it stopped.
it('test_a_waiting_status_shows_once', () => {
  const now = Date.UTC(2027, 0, 2, 5) / 1000
  const wait = { what: 'the bank answers', until: null, event: null, state: 'none' as const }
  const links = [link(1, 'orca', { category: 'in_progress', waiting_on: 'source:orca' })]
  const { container, rerender } = render(<TaskBrief task={task({ status: 'waiting', links, wait })} now={now} />)
  expect(container.querySelector('.panel-h')!.textContent).toBe('Waitingnothing scheduled')
  rerender(<TaskBrief task={task({ status: 'waiting', links, wait: { ...wait, until: now - 9 * 3600, state: 'overdue' } })} now={now} />)
  expect(container.querySelector('.panel-h')!.textContent).toBe('WaitingNot running')
})
