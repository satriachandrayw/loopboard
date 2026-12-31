import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import { clearToken } from '../token'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { board, epicCard, posts, PROJECTS, stubApi, taskView } from '../test/api'
import phoneCss from './taskDetail.css?raw'

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status })
function detail(flags: string[] = []) {
  return {
    epic: { id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'review', stage: 'build', progress: { done: 1, total: 2 }, owner: null, waiting_on: 'human:o', waiting_since: 1, stalled: false, flags, review_owner: 'human', goal: null, next_step: null },
    tasks: [
      taskView(1, 'todo', { summary: 'T-todo' }),
      taskView(2, 'in_progress', { summary: 'T-prog', links_summary: { kanban: { count: 1, state: 'running' }, github: { count: 2, state: 'open' } } }),
      // the task an agent marked done puts `awaiting_confirmation` on the epic
      taskView(4, 'review', { summary: 'T-review', waiting_on: 'human:owner', owner: 'owner',
        flags: flags.filter((f) => f === 'awaiting_confirmation') }),
    ],
    events: [
      { id: 2, at: 200, actor: 'a', via: 'api', kind: 'stall.cleared', payload: {} },
      { id: 1, at: 100, actor: 'a', via: 'api', kind: 'stall.started', payload: {} },
    ],
  }
}
beforeEach(() => { clearToken(); resetAnswerFlag(); resetNoteConfig() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('test_epic_detail_lists_tasks_and_add_task', async () => {
  let created = false
  const f = stubApi({
    '/api/epics/DEMO-E1': () => created ? { ...detail(), tasks: [...detail().tasks, taskView(5, 'todo', { summary: 'T-new' })] } : detail(),
    '/api/projects': PROJECTS,
    '/api/board': board({ todo: [epicCard(1, 'todo', { title: 'Epic' })] }),
    'POST /api/projects/DEMO/tasks': () => { created = true; return taskView(5, 'todo') },
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const tasks = screen.getByRole('region', { name: /^Tasks/ })
  expect(tasks.querySelector('.panel-t')!.textContent).toBe('Tasks · 1 of 2 done')
  expect([...tasks.querySelectorAll('.et-row')].map((r) => r.getAttribute('data-key'))).toEqual(['DEMO-1', 'DEMO-2', 'DEMO-4'])
  const prog = tasks.querySelector('.et-row[data-key="DEMO-2"]')!
  expect(prog.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-2/t-prog')
  expect(prog.querySelector('.et-pill')!.textContent).toBe('In progress')
  await userEvent.click(screen.getByRole('button', { name: 'Add task' }))
  expect((screen.getByLabelText(/^Project/) as HTMLSelectElement).value).toBe('DEMO')
  await waitFor(() => expect((screen.getByLabelText(/^Epic/) as HTMLSelectElement).value).toBe('DEMO-E1'))
  await userEvent.type(screen.getByLabelText(/^Summary/), 'T-new')
  await userEvent.type(screen.getByLabelText(/^Description/), 'd')
  await userEvent.type(screen.getByLabelText(/^Done when/), 'w')
  await userEvent.type(screen.getByLabelText(/^Question for you/), 'Go?')
  await userEvent.type(screen.getByLabelText(/^How to answer/), 'Reply')
  await userEvent.click(screen.getByRole('button', { name: 'Create task' }))
  await screen.findByText('T-new')
  expect(posts(f)[0].body.epic_key).toBe('DEMO-E1')
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('test_confirm_done_only_when_awaiting_confirmation_and_posts', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json(detail())))
  const r = render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('T-todo'))
  expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull()
  r.unmount()
  let confirmed = false
  const f = vi.fn(async (_u: string, i?: RequestInit) => {
    if (i?.method === 'POST') { confirmed = true; return json({}) }
    return json(detail(confirmed ? [] : ['awaiting_confirmation']))
  })
  vi.stubGlobal('fetch', f)
  render(<EpicDetail epicKey="DEMO-E1" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Confirm done' }))
  // the task's own confirm (the epic's only counts for an epic with no tasks), never the epic's
  await waitFor(() => expect(f.mock.calls.some((c) => c[0] === '/api/tasks/DEMO-4/confirm-done' && c[1]?.method === 'POST')).toBe(true))
  expect(f.mock.calls.some((c) => c[0] === '/api/epics/DEMO-E1/confirm-done')).toBe(false)
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull())
})

it('test_activity_newest_first', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json(detail())))
  render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('No longer stalled'))
  const panel = screen.getByRole('region', { name: 'Activity' })
  const items = within(panel).getAllByRole('listitem').map((l) => l.textContent)
  expect(items[0]).toContain('No longer stalled')
  expect(items[1]).toContain('Marked stalled')
})

// The properties in the Details panel on the page (loopboard#55): open its All details and read one row's value.
async function details(): Promise<HTMLElement> {
  const panel = await screen.findByRole('region', { name: 'Details' })
  const all = within(panel).queryByRole('button', { name: /^All details/ })
  if (all) await userEvent.click(all)
  return panel
}
const prop = (sheet: HTMLElement, name: string) =>
  [...sheet.querySelectorAll('.prop')].find((p) => p.querySelector('dt')!.textContent === name)!.querySelector('dd')!

it('test_goal_links_and_relations', async () => {
  const d = detail()
  Object.assign(d.epic, { goal: 'Ship the thing', home_url: 'https://h.test', spec_url: null, plan_url: 'https://p.test' })
  Object.assign(d, {
    relations: [
      { id: 1, kind: 'blocks', from_type: 'task', from_id: 2, to_type: 'epic', to_id: 9 },
      { id: 2, kind: 'blocks', from_type: 'epic', from_id: 7, to_type: 'epic', to_id: 1 },
    ],
  })
  vi.stubGlobal('fetch', vi.fn(async () => json(d)))
  render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('Ship the thing'))
  // the goal is the brief's What
  expect(screen.getByText('Ship the thing').closest('.brief-row')!.querySelector('dt')!.textContent).toBe('What')
  const notes = screen.getByRole('region', { name: 'Notes' })
  for (const [name, href] of [['Home', 'https://h.test'], ['Plan', 'https://p.test']]) {
    const a = within(notes).getByRole('link', { name: new RegExp(`^${name}`) })
    expect(a.getAttribute('href')).toBe(href)
    expect(a.getAttribute('target')).toBe('_blank')
    expect(a.getAttribute('rel')).toContain('noreferrer')
  }
  expect(within(notes).queryByRole('link', { name: /^Spec/ })).toBeNull()
  const sheet = await details()
  expect([...prop(sheet, 'Links').querySelectorAll('li')].map((li) => li.textContent)).toEqual(['T-prog blocks epic #9', 'This epic is blocked by epic #7'])
})

it('test_no_relations_section_when_empty', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({ ...detail(), relations: [] })))
  render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('T-todo'))
  expect(screen.queryByRole('heading', { name: 'Relations' })).toBeNull()
  const links = prop(await details(), 'Links')
  expect(links.textContent).toBe('—')
  expect(links.querySelector('li')).toBeNull()
})

it('test_stage_track_marks_past_and_current_stage', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json(detail())))
  render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('T-todo'))
  const sheet = await details()
  const segs = [...sheet.querySelectorAll('.stage span')].map((s) => s.className)
  expect(segs).toEqual(['d', 'd', 'd', 'c', '', '', ''])
  expect(within(sheet).getByLabelText('Stage: build')).toBeTruthy()
})

it('test_epic_detail_lists_decisions_read_only', async () => {
  const d1 = { id: 1, reply_code: 'D-1', question: 'Ship the demo on Friday?', status: 'open', task_key: null, options: ['a) yes', 'b) no'], pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null, outcome_evidence: null }
  const f = stubApi({ '/api/epics/DEMO-E1': { ...detail(), decisions: [d1] }, '/api/projects': PROJECTS, '/api/health': { answer_enabled: true }, '/api/decisions/D-1': d1 })
  render(<EpicDetail epicKey="DEMO-E1" />)
  const panel = await screen.findByRole('region', { name: 'Decisions' })
  expect(within(panel).getByText(/Ship the demo on Friday\?/)).toBeTruthy()
  expect(within(panel).getByText('Open: waiting on you')).toBeTruthy()
  await new Promise((r) => setTimeout(r, 20))
  expect(f.mock.calls.map((c) => String(c[0])).some((u) => u.includes('/api/decisions/'))).toBe(false)
  expect(panel.querySelectorAll('input, textarea, select')).toHaveLength(0)
})

it('test_epic_detail_without_decisions_has_no_section', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(screen.queryByRole('region', { name: 'Decisions' })).toBeNull()
})

it('test_epic_page_mirrors_task_page_layout', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(container.querySelector('main')!.className).toContain('task-page')
  expect(container.querySelector('.tp-bar .tp-crumbs')!.textContent).toBe('Demo/E1Epic')
  // the project goes up to its status (navigation D2)
  expect(container.querySelector('.tp-crumbs a.tp-proj')!.getAttribute('href')).toBe('#/status?project=DEMO')
  expect(container.querySelector('.tp-main .td-title')!.textContent).toBe('Epic')
  // every section is one panel of the task page's style
  const titles = [...container.querySelectorAll('.tp-main > section.panel')].map((s) => s.getAttribute('aria-label'))
  expect(titles).toEqual(['Brief', 'Tasks · 1 of 2 done', 'Activity'])
  expect([...container.querySelectorAll('aside.tp-side > section.panel')].map((s) => s.getAttribute('aria-label'))).toEqual(['Details', 'Notes'])
  // no absent-field rows: epics have no such fields, so the page shows neither
  expect(screen.queryByText('Done when')).toBeNull()
  expect(screen.queryByText('Labels')).toBeNull()
})

// Progress is the brief's bar and the Tasks heading, not a Details row (loopboard#55: the page says it once).
it('test_properties_show_owner_and_waiting_on_and_progress_once', async () => {
  const d = detail()
  Object.assign(d.epic, { owner: 'jo.doe' })
  stubApi({ '/api/epics/DEMO-E1': d, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(document.querySelector('.epic-brief .prbar-label')!.textContent).toBe('1 of 2 done')
  const sheet = await details()
  expect(sheet.querySelector('.pb')).toBeNull()
  expect([...sheet.querySelectorAll('dt')].map((d) => d.textContent)).not.toContain('Progress')
  expect(prop(sheet, 'Owner').textContent).toBe('jo.doe')
  expect(prop(sheet, 'Waiting on').textContent).toBe('you')
  // The stage track fills the panel width so its seven segments show.
  expect(phoneCss).toContain('.prop dd > .stage-track { width: 100%; }')
  expect(prop(sheet, 'Stage').querySelector('.stagel')?.textContent).toBe('build')
})

it('test_amber_wait_on_epic_page_only_when_waiting_on_owner', async () => {
  const agent = detail()
  agent.epic.waiting_on = 'agent:coder'
  stubApi({ '/api/epics/DEMO-E1': agent, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  let sheet = await details()
  expect(sheet.querySelector('.wait-human')).toBeNull()
  expect(sheet.querySelector('.wait-agent')!.textContent).toBe('coder')
  // A merged-not-live flag is neutral, not amber.
  cleanup()
  const flagged = detail(['merged_not_live'])
  stubApi({ '/api/epics/DEMO-E1': flagged, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(document.querySelector('.eb-flags .flag-merged_not_live')!.classList.contains('flag-red')).toBe(false)
  expect(phoneCss).toContain('.epic-detail .flag:not(.flag-red) { border-color: var(--line); color: var(--mute); }')
  cleanup()
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  sheet = await details()
  expect(sheet.querySelector('.wait-human')!.textContent).toBe('you')
})

it('test_progress_bar_without_tasks', async () => {
  const empty = detail()
  empty.epic.progress = { done: 0, total: 0 }
  stubApi({ '/api/epics/DEMO-E1': empty, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(document.querySelector('.epic-brief .prbar')).toBeNull()
  // with no tasks the Tasks heading still says it
  expect(screen.getByRole('region', { name: /^Tasks/ }).querySelector('.panel-t')!.textContent).toBe('Tasks · 0 of 0 done')
  const sheet = await details()
  expect(sheet.querySelector('.pb')).toBeNull()
})

const EPIC_NOTE = { kind: 'note', ref: "designs/Ann's Board - Design.md", title: "Ann's Board - Design", role: 'design', added_by: 'hermes', added_at: 1 }
const EPIC_URL = { kind: 'url', ref: 'https://docs.test/plan', title: 'Rollout plan', role: 'plan', added_by: 'hermes', added_at: 2 }
const notesPanel = () => screen.getByRole('region', { name: 'Notes' })

it('test_epic_doc_links_show_and_notes_open_in_obsidian_when_a_vault_is_set', async () => {
  stubApi({
    '/api/health': { principal: 'me', obsidian_vault: 'team-notes', obsidian_prefix: 'wiki/' },
    '/api/epics/DEMO-E1': { ...detail(), docs: [EPIC_NOTE, EPIC_URL] }, '/api/projects': PROJECTS,
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const note = await within(notesPanel()).findByRole('link', { name: /Ann's Board - Design/ })
  expect(note.getAttribute('href')).toBe('obsidian://open?vault=team-notes&file=wiki%2Fdesigns%2FAnn%27s%20Board%20-%20Design')
  const url = within(notesPanel()).getByRole('link', { name: /Rollout plan/ })
  expect(url.getAttribute('href')).toBe(EPIC_URL.ref)
  expect(url.getAttribute('target')).toBe('_blank')
  expect([...notesPanel().querySelectorAll('.side-note-role')].map((r) => r.textContent)).toEqual(['Design', 'Plan'])
  expect(notesPanel().querySelector('.panel-aside')!.textContent).toBe('2')
})

it('test_epic_note_links_stay_plain_text_without_a_vault', async () => {
  stubApi({ '/api/health': { principal: 'me' }, '/api/epics/DEMO-E1': { ...detail(), docs: [EPIC_NOTE] }, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(within(notesPanel()).getByText(EPIC_NOTE.title).closest('a')).toBeNull()
  expect(document.querySelector('a[href^="obsidian:"]')).toBeNull()
})

it('test_epic_without_doc_links_still_says_no_notes', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), docs: [] }, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(within(notesPanel()).getByText('No notes')).toBeTruthy()
})

it('test_epic_page_label_lists_the_asking_task_and_where_to_answer', async () => {
  const d = detail(['blocked_needs_input'])
  const ask = { task_key: 'DEMO-4', kind: 'pr', text: 'PR #238 waiting for your review', source: 'github', ref: 'owner/app#238', url: 'https://github.com/owner/app/pull/238' }
  stubApi({ '/api/epics/DEMO-E1': { ...d, epic: { ...d.epic, needs_input: [ask] } }, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  const list = await screen.findByRole('list', { name: 'Needs your input' })
  expect(list.textContent).toContain('PR #238 waiting for your review')
  expect(list.querySelector('a[href="#/task/DEMO-4"]')).not.toBeNull()
  expect(list.querySelector('a[href="https://github.com/owner/app/pull/238"]')!.textContent).toBe('Review app#238')
})

const nextRow = () => [...document.querySelectorAll('.brief-row')].find((r) => r.querySelector('dt')!.textContent === 'Next')!

it('test_next_step_is_worked_out_from_the_tasks_and_links_where_to_act', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Start-when decision only.',
    next_up: { kind: 'ask', task_key: 'DEMO-4', title: 'Approve the copy',
      ask: { kind: 'question', text: 'Ship the new copy?', url: null, ref: null, source: null } } } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const a = nextRow().querySelector('a')!
  expect(a.textContent).toBe('Answer DEMO-4: Ship the new copy?')
  expect(a.getAttribute('href')).toBe('#/task/DEMO-4')
  expect(screen.queryByText(/Start-when decision only/)).toBeNull()
})

it('test_no_next_step_line_when_there_is_nothing_to_say_even_with_a_stored_line', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Start-when decision only.',
    next_up: null } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(nextRow().querySelector('a')).toBeNull()
  expect(nextRow().textContent).toBe('NextNothing next')
  expect(screen.queryByText(/Start-when decision only/)).toBeNull()
})

it('test_next_step_from_an_older_server_without_next_up_shows_no_line', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Hand-written.' } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(nextRow().querySelector('a')).toBeNull()
  expect(screen.queryByText(/Hand-written/)).toBeNull()
})

it('test_next_step_line_has_the_whole_text_on_hover', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic,
    next_up: { kind: 'in_progress', task_key: 'DEMO-2', title: 'Build the form', ask: null } } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const a = nextRow().querySelector('a')!
  expect(a.getAttribute('title')).toBe('DEMO-2 in progress: Build the form')
  expect(nextRow().querySelector('.npill')!.textContent).toBe('Coder')
})
