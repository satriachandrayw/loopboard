// The task page's actions (loopboard#55, design A3): one row of a main action, a second one and More; More opens the
// rest in place with Cancel task apart at its right end; an action that cannot be used stays, disabled, with why.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from '../screens/TaskDetail'
import { resetAnswerFlag } from '../answerFlag'
import { resetNudgeFlag } from '../nudgeFlag'
import { ACTIONS, QUEUE } from '../runnerQueueCopy'
import { clearToken } from '../token'
import { json, mockWidth, posts, stubApi, taskView } from '../test/api'
import { actionsPanel } from '../test/taskPage'

beforeEach(() => { clearToken(); resetNudgeFlag(); resetAnswerFlag(); mockWidth(390) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); resetNudgeFlag(); resetAnswerFlag() })

const link = (id: number, source: string, title: string, category: string, extra: Record<string, unknown> = {}) => ({
  id, ref: `${source}:${id}`, source, external_id: String(id), title, url: `https://x.test/${id}`, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false, ...extra,
})
const ev = (id: number, kind: string, payload: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) =>
  ({ type: 'event', id, at: 10 + id, actor: 'owner', via: 'api', kind, payload, ...extra })
const task = (status: string, extra: Record<string, unknown> = {}) => ({
  ...taskView(41, status, { summary: 'Fix the copy', waiting_on: 'agent:coder', reason: 'In progress' }),
  merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], ask: null, decisions: [],
  events: [], activity: [ev(1, 'task.created')], activity_total: 1, ...extra,
})
const msg = (id: number, kind: string, state = 'queued') => ({ id, runner: 'hermes', kind, target: 'kanban:k_1', pr: null,
  pr_url: null, relay: null, task_key: 'DEMO-41', task_summary: 'Fix the copy', decision_code: null, text: null,
  created_by: 'human:owner', created_at: 20, delivered_at: null, delivered_evidence: null, acted_at: null,
  acted_evidence: null, reply: null, state })
const queue = (extra: Record<string, unknown> = {}) => ({ runner: 'hermes', target: 'kanban:k_1', tracked_only: false,
  source_url: null, review: null, can_send: true, messages: [], ...extra })
const HEALTH = { ok: true, principal: 'owner', nudge_enabled: true, bump_enabled: true }
const REVIEW = { pr: 'github:demo/shop#14', url: 'https://x.test/14', runner: 'hermes', target: 'kanban:k_1', relay: null }

// The four tasks of the drawings (round 1's seeds), with the Worker's answers.
const WORKING = task('in_progress', { links_summary: { kanban: { count: 1, state: 'in_progress' } },
  links: [link(1, 'kanban', 'Card', 'in_progress', { owner: 'agent:coder' })] })
const REVIEWING = task('review', { waiting_on: 'human:owner', reason: 'Review: a PR waits on you',
  links_summary: { kanban: { count: 1, state: 'in_progress' }, github: { count: 1, state: 'review' } },
  links: [link(1, 'kanban', 'Card', 'in_progress', { owner: 'agent:coder' }),
    { ...link(14, 'github', 'Shop PR', 'review', { waiting_on: 'human:owner' }), ref: 'github:demo/shop#14' }],
  ask: { ask_kind: 'review', question: 'Merge PR shop#14?', answer_how: 'Merge, Send back or Close.', reply_code: null,
    auto: true, missing_question: false } })
const CONFIRMING = task('review', { flags: ['awaiting_confirmation'], reason: 'Done by an agent; waiting for a human to confirm',
  ask: { ask_kind: 'confirm', question: 'The agent says this is done. Is it?', answer_how: 'Press Confirm done.',
    reply_code: null, auto: true, missing_question: false } })
const DONE = task('done', { waiting_on: null, reason: 'Moved by hand' })

const routes = (t: unknown, q: unknown) => ({
  'GET /api/tasks/DEMO-41': t, 'GET /api/tasks/DEMO-41/messages': q,
  '/api/epics/DEMO-E1': { epic: { key: 'DEMO-E1', title: 'Shop', goal: null } }, '/api/health': HEALTH,
})
const row = (p: HTMLElement) => within(within(p).getByRole('group', { name: 'Main actions' })).getAllByRole('button')
const more = (p: HTMLElement) => within(within(p).getByRole('group', { name: 'More actions' })).getAllByRole('button')
const labels = (bs: HTMLElement[]) => bs.map((b) => `${b.textContent}${(b as HTMLButtonElement).disabled ? ' (off)' : ''}`)
const reasons = (p: HTMLElement) => [...p.querySelectorAll('.ta-why')].map((x) => x.textContent)
const ready = async (first: string) => {
  const p = await actionsPanel()
  await waitFor(() => expect(row(p)[0].textContent).toBe(first))
  return p
}

it('test_row_and_more_per_state', async () => {
  const cases: [string, unknown, unknown, string[], string[]][] = [
    ['agent at work', WORKING, queue(), ['Nudge', 'Ask to validate', 'More'], ['Confirm done', 'Cancel task']],
    ['in review', REVIEWING, queue({ review: REVIEW }), ['Merge', 'Send back', 'More'],
      ['Close', 'Nudge', 'Ask to validate', 'Confirm done', 'Cancel task']],
    ['waits for his Confirm done', CONFIRMING, queue({ target: 'task:DEMO-41', unlinked: true, agent: 'coder' }),
      ['Confirm done', 'Nudge', 'More'], ['Ask to validate (off)', 'Move ▾', 'Cancel task']],
    ['done, no agent', DONE, queue(), ['Move ▾', 'Nudge (off)', 'More'], ['Ask to validate (off)', 'Cancel task']],
  ]
  for (const width of [390, 1133]) {
    for (const [name, t, q, first, rest] of cases) {
      mockWidth(width)
      stubApi(routes(t, q))
      render(<TaskDetail taskKey="DEMO-41" />)
      const p = await ready(first[0].replace(' ▾', ' ▾'))
      expect(labels(row(p)), `${name} · ${width}`).toEqual(first)
      expect(p.querySelector('.ta-more')).toBeNull() // More is closed until he opens it
      await userEvent.click(within(p).getByRole('button', { name: 'More' }))
      expect(labels(more(p)), `${name} · ${width}`).toEqual(rest)
      const cancel = within(p).getByRole('button', { name: 'Cancel task' })
      expect(cancel.closest('.ta-more')).toBeTruthy() // apart from the main action, at the end of More
      expect(cancel.classList.contains('ta-cancel')).toBe(true)
      expect(row(p)[0].classList.contains('ta-main')).toBe(true)
      await userEvent.click(within(p).getByRole('button', { name: 'Less' }))
      expect(p.querySelector('.ta-more')).toBeNull()
      cleanup()
    }
  }
})

// The review's question is the panel's heading, the Confirm card is the panel: no second card asks either.
it('test_the_page_asks_the_review_and_the_confirm_once', async () => {
  stubApi(routes(REVIEWING, queue({ review: REVIEW })))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Merge')
  expect(p.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you · Merge PR shop#14?')
  expect(p.classList.contains('panel-you')).toBe(true)
  expect(screen.queryByRole('region', { name: 'Your answer' })).toBeNull()
  expect(screen.getAllByRole('button', { name: 'Merge' })).toHaveLength(1)
  expect(document.querySelectorAll('.pr-row button')).toHaveLength(0)
  r.unmount()
  stubApi(routes(CONFIRMING, queue({ target: 'task:DEMO-41', unlinked: true, agent: 'coder' })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const c = await ready('Confirm done')
  expect(c.querySelector('.panel-h h2')!.textContent).toBe('Waiting on you')
  expect(screen.queryByRole('region', { name: 'Your answer' })).toBeNull()
  expect(screen.getAllByRole('button', { name: 'Confirm done' })).toHaveLength(1)
})

it('test_disabled_actions_say_why_in_plain_words', async () => {
  // Done, no agent: Nudge and Ask to validate share one reason, shown once.
  stubApi(routes(DONE, queue()))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Move ▾')
  expect(reasons(p)).toEqual([ACTIONS.noAgent])
  await userEvent.click(within(p).getByRole('button', { name: 'More' }))
  expect(reasons(p)).toEqual([ACTIONS.noAgent])
  r.unmount()
  // No agent record yet: Ask to validate waits until an agent's work is linked.
  stubApi(routes(CONFIRMING, queue({ target: 'task:DEMO-41', unlinked: true, agent: 'coder' })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const c = await ready('Confirm done')
  expect(c.querySelector('.ta-hint')!.textContent).toMatch(/^An agent finds who has this work, or starts it/) // where a nudge goes
  await userEvent.click(within(c).getByRole('button', { name: 'More' }))
  expect(reasons(c)).toEqual([ACTIONS.unlinked])
  expect(c.querySelector('.ta-hint')).toBeNull() // the reason says it now: the page says it once
  // No reason or hint names a record id.
  expect(c.textContent).not.toMatch(/kanban:|task:DEMO|k_1/)
})

it('test_no_hint_names_a_record_id', async () => {
  stubApi(routes(WORKING, queue()))
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Nudge')
  expect(p.querySelector('.ta-hint')!.textContent).toBe('Coder is working: it reads this on its next step. Shows Delivered, then Acted.')
  expect(document.querySelector('.task-page')!.textContent).not.toMatch(/kanban:k_1/)
})

// Ask to validate: one tap sends it, its queued row shows, and the button waits; a second tap sends nothing more.
it('test_ask_to_validate_sends_at_one_tap_once', async () => {
  let sent = false
  let release: () => void = () => {}
  const f = stubApi({
    ...routes(WORKING, queue()),
    'GET /api/tasks/DEMO-41': () => sent ? { ...WORKING, activity: [ev(2, 'task.message_queued', { kind: 'validate', runner: 'hermes' },
      { message: { kind: 'validate', text: null, runner: 'hermes', delivered_at: null, acted_at: null, reply: null } }),
    ev(1, 'task.created')], activity_total: 2 } : WORKING,
    'GET /api/tasks/DEMO-41/messages': () => queue({ messages: sent ? [msg(9, 'validate')] : [] }),
    'POST /api/tasks/DEMO-41/messages': () => new Promise((done) => { release = () => { sent = true; done(json({ id: 9 }, 201)) } }),
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Nudge')
  const validate = within(p).getByRole('button', { name: 'Ask to validate' })
  await userEvent.click(validate)
  await userEvent.click(validate) // a second tap while the first is on its way
  release()
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'validate' } }]))
  const act = screen.getByRole('region', { name: 'Activity' })
  await waitFor(() => expect(act.querySelector('[data-id="e2"]')).toBeTruthy()) // its queued row, at once
  await waitFor(() => expect((within(p).getByRole('button', { name: 'Ask to validate' }) as HTMLButtonElement).disabled).toBe(true))
  expect(reasons(p)).toEqual([ACTIONS.validateQueued('Coder')])
  await userEvent.click(within(p).getByRole('button', { name: 'Ask to validate' }))
  expect(posts(f)).toHaveLength(1)
})

// One Cancel task: it asks once more, then tells the agent and sets the status.
it('test_cancel_task_tells_the_agent_then_sets_the_status', async () => {
  let canceled = false
  const f = stubApi({
    ...routes(WORKING, queue()),
    'GET /api/tasks/DEMO-41': () => canceled ? { ...WORKING, status: 'canceled' } : WORKING,
    'POST /api/tasks/DEMO-41/messages': () => json({ id: 9 }, 201),
    'POST /api/tasks/DEMO-41/status': () => { canceled = true; return {} },
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel(true)
  await userEvent.click(await within(p).findByRole('button', { name: 'Cancel task' }))
  expect(posts(f)).toEqual([]) // it asks first
  expect(within(p).getByText(ACTIONS.cancelAsk('Coder'))).toBeTruthy()
  await userEvent.click(within(p).getByRole('button', { name: ACTIONS.keep }))
  expect(within(p).queryByRole('button', { name: 'Yes, cancel DEMO-41' })).toBeNull()
  await userEvent.click(within(p).getByRole('button', { name: 'Cancel task' }))
  await userEvent.click(within(p).getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'cancel' } },
    { url: '/api/tasks/DEMO-41/status', body: { status: 'canceled' } }]))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Actions' })).toBeNull()) // a canceled task has none
})

it('test_cancel_task_says_so_when_the_status_half_fails_and_a_second_press_only_sets_it', async () => {
  let told = false
  let fail = true
  const f = stubApi({
    ...routes(WORKING, queue()),
    'GET /api/tasks/DEMO-41/messages': () => queue({ messages: told ? [msg(9, 'cancel')] : [] }),
    'POST /api/tasks/DEMO-41/messages': () => { told = true; return json({ id: 9 }, 201) },
    'POST /api/tasks/DEMO-41/status': () => fail ? json({ detail: 'boom' }, 500) : {},
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel(true)
  await userEvent.click(await within(p).findByRole('button', { name: 'Cancel task' }))
  await userEvent.click(within(p).getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  expect((await within(p).findByRole('alert')).textContent).toBe(ACTIONS.cancelHalf('Coder'))
  fail = false
  await userEvent.click(within(p).getByRole('button', { name: 'Cancel task' }))
  expect(within(p).getByText(ACTIONS.cancelAsk(null))).toBeTruthy() // the agent was told: only the status is left
  await userEvent.click(within(p).getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  await waitFor(() => expect(posts(f).map((x) => `${x.url} ${JSON.stringify(x.body)}`)).toEqual([
    '/api/tasks/DEMO-41/messages {"kind":"cancel"}',
    '/api/tasks/DEMO-41/status {"status":"canceled"}',
    '/api/tasks/DEMO-41/status {"status":"canceled"}']))
})

it('test_cancel_task_changes_nothing_when_the_agent_cannot_be_told', async () => {
  const f = stubApi({
    ...routes(WORKING, queue()),
    'POST /api/tasks/DEMO-41/messages': () => json({ detail: 'boom' }, 500),
  })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel(true)
  await userEvent.click(await within(p).findByRole('button', { name: 'Cancel task' }))
  await userEvent.click(within(p).getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  expect((await within(p).findByRole('alert')).textContent).toBe(ACTIONS.cancelNotTold('Coder'))
  expect(posts(f).map((x) => x.url)).toEqual(['/api/tasks/DEMO-41/messages']) // no status change
})

it('test_cancel_task_with_no_agent_only_sets_the_status', async () => {
  const f = stubApi({ ...routes(DONE, queue()), 'POST /api/tasks/DEMO-41/status': {} })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel(true)
  await userEvent.click(await within(p).findByRole('button', { name: 'Cancel task' }))
  expect(within(p).getByText(ACTIONS.cancelAsk(null))).toBeTruthy()
  await userEvent.click(within(p).getByRole('button', { name: 'Yes, cancel DEMO-41' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/status', body: { status: 'canceled' } }]))
})

// Send back with the PR: its note goes back with the PR; Merge asks once more before it goes.
it('test_send_back_and_merge_from_the_row', async () => {
  const f = stubApi({ ...routes(REVIEWING, queue({ review: REVIEW })), 'POST /api/tasks/DEMO-41/messages': () => json({ id: 9 }, 201) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Merge')
  await userEvent.click(within(p).getByRole('button', { name: 'Send back' }))
  const form = within(p).getByRole('form', { name: 'Send back' })
  const send = within(form).getByRole('button', { name: 'Send it back' })
  expect((send as HTMLButtonElement).disabled).toBe(true) // it says what is wrong
  await userEvent.type(within(form).getByRole('textbox'), 'The empty case fails.')
  await userEvent.click(send)
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'send_back', text: 'The empty case fails.' } }]))
  await userEvent.click(within(p).getByRole('button', { name: 'Merge' }))
  expect(posts(f)).toHaveLength(1) // not yet: it asks once more
  await userEvent.click(within(p).getByRole('button', { name: 'Ask the agent to merge' }))
  await waitFor(() => expect(posts(f)[1]).toEqual({ url: '/api/tasks/DEMO-41/messages', body: { kind: 'merge' } }))
})

// A task tracked only, with the switches off: Nudge and Ask to validate say so once, with where to answer it.
it('test_a_tracked_only_task_says_where_to_answer_it', async () => {
  stubApi({ ...routes(task('in_progress', { links: [link(5, 'paperclip', 'Paper work', 'in_progress')],
    links_summary: { paperclip: { count: 1, state: 'in_progress' } } }),
  queue({ runner: null, target: null, tracked_only: true, source_url: 'https://x.test/5' })), '/api/health': { ok: true, principal: 'owner' } })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await actionsPanel(true)
  await waitFor(() => expect(reasons(p)).toEqual([`${QUEUE.refused.tracked_only} ${QUEUE.answerAt}`]))
  expect(within(p).getByRole('link', { name: QUEUE.answerAt }).getAttribute('href')).toBe('https://x.test/5')
  expect(labels(row(p))).toEqual(['Confirm done', 'Nudge (off)', 'Less'])
})


// Work of a source on the gateway: an action its source takes is there and works as any other; one it does not take is not there.
const DESK = task('in_progress', { links_summary: { 'desk work': { count: 1, state: 'in_progress', source: 'desk', kind: 'work', agent: true, acts: true } },
  links: [link(1, 'desk', 'Item', 'in_progress', { kind: 'work', agent: true, acts: true, owner: 'agent:coder' })] })
const desk = (declared: string[], extra = {}) => queue({ ...(declared.length ? { runner: 'desk', target: 'desk:W-1', tracked_only: false } : { runner: null, target: null, tracked_only: true }),
  source: 'desk', source_url: 'https://desk.example/1', declared, ...extra })

it('test_gateway_work_shows_only_the_actions_its_source_takes', async () => {
  const f = stubApi({ ...routes(DESK, desk(['note'])), 'POST /api/tasks/DEMO-41/messages': () => new Response(JSON.stringify({ detail: 'no_answer' }), { status: 503 }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Nudge')
  expect(labels(row(p))).toEqual(['Nudge', 'Confirm done', 'More'])
  expect(reasons(p)).toEqual([])
  expect(within(p).queryByRole('button', { name: 'Ask to validate' })).toBeNull()
  await userEvent.click(within(p).getByRole('button', { name: 'Nudge' }))
  await userEvent.type(within(p).getByRole('textbox'), 'Add a test')
  await userEvent.click(within(p).getByRole('button', { name: 'Send' }))
  expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'comment', text: 'Add a test' } }])
  expect((await within(p).findByRole('alert')).textContent).toBe(QUEUE.noAnswer)
  expect((within(p).getByRole('textbox') as HTMLTextAreaElement).value).toBe('Add a test')
})

it('test_gateway_work_with_nothing_declared_shows_no_action_and_no_link_without_a_page', async () => {
  stubApi(routes(DESK, desk([])))
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Confirm done')
  expect(labels(row(p))).toEqual(['Confirm done', 'More'])
  expect([reasons(p), within(p).queryByRole('link')]).toEqual([[], null])
  expect(p.textContent).toContain(ACTIONS.own)
})

it('test_a_review_offers_what_the_source_of_the_work_takes', async () => {
  const pr = { pr: 'github:a/b#2', url: 'https://x.test/2', runner: 'desk', target: 'desk:W-1', relay: null }
  const t = { ...DESK, waiting_on: 'human:owner', links: [...DESK.links, link(2, 'github', 'Change', 'review', { kind: 'change' })] }
  stubApi(routes(t, desk(['note', 'merge'], { review: { ...pr, declared: ['note', 'merge'] } })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Merge')
  expect(labels(row(p))).toEqual(['Merge', 'Nudge', 'More'])
  expect(p.textContent).toContain('go to Coder through Desk')
})

// A message that did not go, or still waits for a reason, says so under the actions. One that arrived is only in the activity.
it.each([[{ state: 'not_sent', not_sent_reason: 'record_canceled' }, 'The work was already canceled'], [{ state: 'queued', held_reason: 'unsure' }, 'never sends it twice'],
  [{ state: 'not_sent', not_sent_reason: 'own_word', evidence: 'the shelf is full' }, 'Desk says: the shelf is full'], [{ state: 'queued' }, null], [{ state: 'delivered', delivered_at: 5 }, null]])(
  'test_what_became_of_a_message_to_the_gateway %o', async (more, words) => {
    const m = { id: 9, runner: 'desk', source: 'desk', command: 'm_1', kind: 'comment', target: 'desk:W-1', text: 'Add a test', created_at: 1_770_000_000, delivered_at: null, acted_at: null, reply: null, ...more }
    stubApi(routes(DESK, desk(['note'], { messages: [m] })))
    render(<TaskDetail taskKey="DEMO-41" />)
    await ready('Nudge')
    const panel = screen.queryByText('Your nudge to Coder')?.closest('.panel')
    if (words) expect(panel!.textContent).toContain(words)
    else expect(panel ?? null).toBeNull()
  })

it('test_a_message_that_did_not_go_is_sent_again_with_one_tap', async () => {
  const m = { id: 9, runner: 'desk', source: 'desk', command: 'm_1', kind: 'send_back', target: 'desk:W-1', text: 'Add a test', created_at: 1_770_000_000, delivered_at: null, acted_at: null, reply: null,
    state: 'not_sent', not_sent_reason: 'too_old' }
  const f = stubApi({ ...routes(DESK, desk(['note', 'send_back'], { messages: [m] })), 'POST /api/tasks/DEMO-41/messages': {} })
  render(<TaskDetail taskKey="DEMO-41" />)
  const panel = (await screen.findByText('Your Send back to Coder')).closest('.panel')!
  expect(panel.textContent).toContain('Coder did not get it. It waited more than 24 hours')
  await userEvent.click(within(panel as HTMLElement).getByRole('button', { name: QUEUE.again }))
  expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-41/messages', body: { kind: 'send_back', text: 'Add a test' } }])
})

// Linked work nobody has started (loopboard#129): Confirm done waits under More, and with no agent on it the panel says
// so in words; a question above it is the one thing to do.
const ISSUE = { links_summary: { 'github-issues': { count: 1, state: 'todo', kind: 'request' } },
  links: [link(7, 'github-issues', 'Gift wrapping', 'backlog', { kind: 'request' })], reason: "Todo: linked items haven't started" }
const ASK = { ask_kind: 'decide', question: 'What should it cost?', answer_how: 'Tell your agent.', reply_code: null, auto: false,
  missing_question: false, in_words: true }
const NONE = queue({ runner: null, target: null })
const note = (p: HTMLElement) => p.querySelector('.ta-note')?.textContent ?? null

it('test_a_question_on_work_nobody_started_is_the_one_thing_to_do', async () => {
  for (const ask of [ASK, { ...ASK, reply_code: 'D-1' }]) {
    stubApi(routes(task('todo', { ...ISSUE, waiting_on: 'human:owner', ask, ...(ask.reply_code ? { open_asks: [ask] } : {}) }), NONE))
    render(<TaskDetail taskKey="DEMO-41" />)
    const p = await ready('More')
    const box = screen.getByRole('region', { name: 'Your answer' })
    expect(box.querySelector('.q')!.textContent).toBe('What should it cost?')
    // While nothing can be sent from here the card itself says how to answer, on the phone too.
    if (!ask.reply_code) expect(await within(box).findByText('Tell your agent.')).toBeTruthy()
    expect([labels(row(p)), note(p), reasons(p)]).toEqual([['More'], ACTIONS.untaken(true), []])
    expect(p.querySelector('.ta-main')).toBeNull()
    await userEvent.click(within(p).getByRole('button', { name: 'More' }))
    expect(labels(more(p))).toEqual(['Nudge (off)', 'Ask to validate (off)', 'Confirm done', 'Cancel task'])
    expect(reasons(p)).toEqual([ACTIONS.noAgent]) // the nudge's own; why nothing can be validated is said once, above
    await userEvent.click(within(p).getByRole('button', { name: 'Confirm done' }))
    expect(within(p).getByText(ACTIONS.linkedConfirm)).toBeTruthy() // still reachable, still asks once more
    cleanup()
  }
})

it('test_a_question_on_untaken_work_keeps_a_nudge_that_goes_but_never_as_the_main_button', async () => {
  const t = task('todo', { ...ISSUE, waiting_on: null, not_started: true, ask: { ...ASK, reply_code: 'D-1' } })
  stubApi(routes(t, queue({ target: 'task:DEMO-41', unlinked: true, agent: 'coder' })))
  const r = render(<TaskDetail taskKey="DEMO-41" />)
  const p = await ready('Nudge')
  expect([labels(row(p)), note(p), p.querySelector('.ta-main')]).toEqual([['Nudge', 'More'], ACTIONS.untaken(true), null])
  r.unmount()
  // No runner reaches the agent it would go to: that reason and its link wait under More.
  stubApi(routes(t, queue({ runner: null, target: null, no_runner: 'unknown', agent: 'coder', source_url: 'https://x.test/7',
    source_status: { source: 'github-issues', ref: 'demo/shop#7', url: 'https://x.test/7', status: 'open', category: 'backlog', synced_at: 1 } })))
  render(<TaskDetail taskKey="DEMO-41" />)
  const u = await ready('More')
  expect(note(u)).toBe(ACTIONS.untaken(true))
  await userEvent.click(within(u).getByRole('button', { name: 'More' }))
  expect(reasons(u)[0]).toMatch(/reach Coder yet/)
})

it('test_confirm_done_leaves_the_row_only_while_no_linked_work_has_started', async () => {
  const todo = (extra = {}) => task('todo', { ...ISSUE, waiting_on: null, ...extra })
  const cases: [string, unknown, unknown, string[], string | null][] = [
    ['no question', todo(), NONE, ['More'], ACTIONS.untaken(false)],
    ['an optional question', todo({ ask: { ...ASK, optional: true } }), NONE, ['More'], ACTIONS.untaken(false)],
    ['an agent reached', todo({ waiting_on: 'agent:coder', links_summary: { kanban: { count: 1, state: 'todo' } } }), queue(),
      ['Nudge', 'Ask to validate', 'More'], null],
    ['only a nudge declared', todo({ waiting_on: 'agent:coder' }), desk(['note']), ['Nudge', 'More'], null],
    ['part of it finished', todo({ links_summary: { 'github-issues': { count: 2, state: 'done', states: [{ state: 'todo', count: 1 },
      { state: 'done', count: 1 }] } } }), NONE, ['Confirm done', 'Nudge (off)', 'More'], null],
    ['finished, its issue open', task('review', { ...ISSUE, waiting_on: 'agent:coder', links_summary: { ...ISSUE.links_summary,
      orca: { count: 1, state: 'done', kind: 'work' } } }), queue(), ['Nudge', 'Ask to validate', 'More'], null],
    ['in progress', task('in_progress', { ...ISSUE, waiting_on: null }), NONE, ['Confirm done', 'Nudge (off)', 'More'], null],
  ]
  for (const [name, t, q, first, said] of cases) {
    stubApi(routes(t, q))
    render(<TaskDetail taskKey="DEMO-41" />)
    const p = await ready(first[0])
    expect([labels(row(p)), note(p)], name).toEqual([first, said])
    await userEvent.click(within(p).getByRole('button', { name: 'More' }))
    expect(within(p).getByRole('button', { name: 'Confirm done' }), name).toBeTruthy()
    cleanup()
  }
})
