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
      taskView(4, 'review', { summary: 'T-review', waiting_on: 'human:owner', owner: 'owner' }),
    ],
    events: [
      { id: 2, at: 200, actor: 'a', via: 'api', kind: 'newer', payload: {} },
      { id: 1, at: 100, actor: 'a', via: 'api', kind: 'older', payload: {} },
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
  expect(screen.getByText('Tasks · 1/2 done')).toBeTruthy()
  const rows = screen.getAllByRole('row')
  expect(rows.map((r) => r.querySelector('.key')?.textContent ?? r.textContent)).toEqual(['DEMO-1', 'DEMO-2', 'DEMO-4', '+ Add task'])
  const prog = rows[1]
  expect(prog.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-2')
  expect([...prog.querySelectorAll('.chip-link')].map((c) => c.textContent)).toEqual(['🗂 1 card running', '⑂ 2 PRs open'])
  expect(prog.querySelector('.status')!.textContent).toBe('In progress')
  expect(rows[2].querySelector('.own')!.textContent).toBe('owner')
  await userEvent.click(screen.getByRole('button', { name: '+ Add task' }))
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
  await waitFor(() => expect(f.mock.calls.some((c) => c[0] === '/api/epics/DEMO-E1/confirm-done' && c[1]?.method === 'POST')).toBe(true))
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Confirm done' })).toBeNull())
})

it('test_activity_newest_first', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json(detail())))
  render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText(/newer/))
  const items = screen.getAllByRole('listitem').map((l) => l.textContent)
  expect(items[0]).toContain('newer')
  expect(items[1]).toContain('older')
})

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
  expect(screen.getByText('Ship the thing').previousElementSibling!.textContent).toBe('Goal')
  expect(screen.getByRole('heading', { name: 'Goal' })).toBeTruthy()
  for (const [name, href] of [['Home', 'https://h.test'], ['Plan', 'https://p.test']]) {
    const a = screen.getByRole('link', { name })
    expect(a.getAttribute('href')).toBe(href)
    expect(a.getAttribute('target')).toBe('_blank')
    expect(a.getAttribute('rel')).toBe('noreferrer')
  }
  expect(screen.queryByRole('link', { name: 'Spec' })).toBeNull()
  const linksRow = [...document.querySelectorAll('aside.td-side .prop')].find((p) => p.querySelector('dt')!.textContent === 'Links')!
  expect([...linksRow.querySelectorAll('li')].map((li) => li.textContent)).toEqual(['T-prog blocks epic #9', 'This epic is blocked by epic #7'])
})

it('test_no_relations_section_when_empty', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({ ...detail(), relations: [] })))
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('T-todo'))
  expect(screen.queryByRole('heading', { name: 'Relations' })).toBeNull()
  const links = [...container.querySelectorAll('aside.td-side .prop')].find((p) => p.querySelector('dt')!.textContent === 'Links')!
  expect(links.querySelector('dd')!.textContent).toBe('—')
  expect(links.querySelector('li')).toBeNull()
})

it('test_stage_track_marks_past_and_current_stage', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json(detail())))
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await waitFor(() => screen.getByText('T-todo'))
  const segs = [...container.querySelectorAll('.stage span')].map((s) => s.className)
  expect(segs).toEqual(['d', 'd', 'd', 'c', '', '', ''])
  expect(screen.getByLabelText('Stage: build')).toBeTruthy()
})

it('test_epic_detail_lists_decisions_read_only', async () => {
  const d1 = { id: 1, reply_code: 'D-1', question: 'Ship the demo on Friday?', status: 'open', task_key: 'DEMO-1', options: ['a) yes', 'b) no'], pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null, outcome_evidence: null }
  const f = stubApi({ '/api/epics/DEMO-E1': { ...detail(), decisions: [d1] }, '/api/projects': PROJECTS, '/api/health': { answer_enabled: true }, '/api/decisions/D-1': d1 })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByRole('heading', { name: 'Decisions' })
  expect(screen.getByText('Ship the demo on Friday?')).toBeTruthy()
  expect(screen.getByText('a) yes')).toBeTruthy()
  expect(screen.getByText('b) no')).toBeTruthy()
  await new Promise((r) => setTimeout(r, 20))
  expect(f.mock.calls.map((c) => String(c[0])).some((u) => u.includes('/api/decisions/'))).toBe(false)
  expect(document.querySelectorAll('.decisions button, .decisions input, .decisions textarea')).toHaveLength(0)
})

it('test_epic_detail_without_decisions_has_no_section', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(screen.queryByRole('heading', { name: 'Decisions' })).toBeNull()
})

it('test_epic_page_mirrors_task_page_layout', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(container.querySelector('.td-head .td-title')!.textContent).toBe('Epic')
  const side = container.querySelector('aside.td-side')!
  expect(side.getAttribute('aria-label')).toBe('Properties')
  expect([...side.querySelectorAll('.prop dt')].map((d) => d.textContent)).toEqual(['Stage', 'Progress', 'Change type', 'Format', 'Owner', 'Waiting on', 'Project', 'Links'])
  expect(side.querySelector('.td-main')).toBeNull()
})

it('test_main_column_sections_and_no_absent_fields', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const heads = [...container.querySelectorAll('.td-main > section > h2')].map((h) => h.textContent)
  expect(heads).toEqual(['Goal', 'Tasks · 1/2 done', 'Activity', 'Docs'])
  // No absent-field rows: epics have no such fields, so the page shows neither.
  expect(screen.queryByText('Done when')).toBeNull()
  expect(screen.queryByText('Labels')).toBeNull()
})

it('test_properties_show_progress_owner_and_waiting_on', async () => {
  const d = detail()
  Object.assign(d.epic, { owner: 'jo.doe' })
  stubApi({ '/api/epics/DEMO-E1': d, '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const dd = (name: string) =>
    [...container.querySelectorAll('aside.td-side .prop')].find((p) => p.querySelector('dt')!.textContent === name)!.querySelector('dd')!
  expect(dd('Progress').textContent).toBe('1/2')
  expect(dd('Owner').textContent).toBe('jo.doe')
  expect(dd('Waiting on').textContent).toBe('you')
  // The stage track fills the panel width so its seven segments show.
  expect(phoneCss).toContain('.prop dd > .stage-track { width: 100%; }')
  // The panel names the current stage under the track (the track carries the position).
  expect(dd('Stage').querySelector('.stagel')?.textContent).toBe('build')
})

it('test_amber_wait_on_epic_page_only_when_waiting_on_owner', async () => {
  const agent = detail()
  agent.epic.waiting_on = 'agent:coder'
  stubApi({ '/api/epics/DEMO-E1': agent, '/api/projects': PROJECTS })
  const a = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(a.container.querySelector('aside.td-side .wait-human')).toBeNull()
  expect(a.container.querySelector('aside.td-side .wait-agent')!.textContent).toBe('coder')
  // A merged-not-live flag is neutral, not amber, and the agent wait stays teal.
  cleanup()
  const flagged = detail(['merged_not_live'])
  flagged.epic.waiting_on = 'agent:coder'
  stubApi({ '/api/epics/DEMO-E1': flagged, '/api/projects': PROJECTS })
  const g = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(g.container.querySelector('aside.td-side .wait-agent')).toBeTruthy()
  expect(g.container.querySelector('.foot .flag-merged_not_live')!.classList.contains('flag-red')).toBe(false)
  expect(phoneCss).toContain('.epic-detail .flag:not(.flag-red) { border-color: var(--line); color: var(--mute); }')
  cleanup()
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const h = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(h.container.querySelector('aside.td-side .wait-human')!.textContent).toBe('you')
})

it('test_side_panel_follows_main_column_and_stacks_on_phone', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const main = container.querySelector('.td-main')!
  const side = container.querySelector('aside.td-side')!
  expect(container.querySelector('.epic-tasks td.own')).toBeTruthy()
  expect(phoneCss).toContain('.epic-tasks td.own { overflow-wrap: anywhere; }')
  expect(main.compareDocumentPosition(side) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  // Phone (640 px and below): one column, the panel loses its sticky position and stacks under the main column.
  const phone = phoneCss.slice(phoneCss.indexOf('@media (max-width: 640px)'))
  expect(phone).toContain('.td-cols { grid-template-columns: minmax(0, 1fr);')
  expect(phone).toContain('.td-side { position: static; }')
})

it('test_long_task_owner_wraps_in_its_cell', async () => {
  const d = detail()
  d.tasks[0] = taskView(1, 'todo', { summary: 'T-todo', owner: 'W'.repeat(64) })
  stubApi({ '/api/epics/DEMO-E1': d, '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const own = container.querySelector('.epic-tasks td.own')!
  expect(own.textContent).toBe('W'.repeat(64))
  expect(phoneCss).toContain('.epic-tasks td.own { overflow-wrap: anywhere; }')
})

it('test_progress_bar_fill_matches_n_of_m', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  const a = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const row = (c: HTMLElement) => [...c.querySelectorAll('aside.td-side .prop')].find((p) => p.querySelector('dt')!.textContent === 'Progress')!
  expect(row(a.container).textContent).toContain('1/2')
  expect((row(a.container).querySelector('.pb i') as HTMLElement).style.width).toBe('50%')
  cleanup()
  const empty = detail()
  empty.epic.progress = { done: 0, total: 0 }
  stubApi({ '/api/epics/DEMO-E1': empty, '/api/projects': PROJECTS })
  const b = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(row(b.container).querySelector('dd')!.textContent).toBe('0/0')
  expect(row(b.container).querySelector('.pb i')).toBeNull()
})

it('test_done_epic_keeps_stage_chip_and_docs_links_are_underlined', async () => {
  const d = detail()
  Object.assign(d.epic, { column: 'done', home_url: 'https://h.test' })
  stubApi({ '/api/epics/DEMO-E1': d, '/api/projects': PROJECTS })
  const { container } = render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(container.querySelector('.td-top .lbl')!.textContent).toBe('done')
  expect(phoneCss).toContain('.td-docs a { color: var(--acc); text-decoration: underline; }')
})

const EPIC_NOTE = { kind: 'note', ref: "designs/Ann's Board - Design.md", title: "Ann's Board - Design", role: 'design', added_by: 'hermes', added_at: 1 }
const EPIC_URL = { kind: 'url', ref: 'https://docs.test/plan', title: 'Rollout plan', role: 'plan', added_by: 'hermes', added_at: 2 }
const docsSection = () => screen.getByRole('heading', { name: 'Docs' }).closest('section')!

it('test_epic_doc_links_show_and_notes_open_in_obsidian_when_a_vault_is_set', async () => {
  stubApi({
    '/api/health': { principal: 'me', obsidian_vault: 'team-notes', obsidian_prefix: 'wiki/' },
    '/api/epics/DEMO-E1': { ...detail(), docs: [EPIC_NOTE, EPIC_URL] }, '/api/projects': PROJECTS,
  })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const list = within(docsSection()).getByRole('list', { name: 'Doc links' })
  const note = await within(list).findByRole('link', { name: "Ann's Board - Design" })
  expect(note.getAttribute('href')).toBe('obsidian://open?vault=team-notes&file=wiki%2Fdesigns%2FAnn%27s%20Board%20-%20Design')
  expect(within(list).getByText(EPIC_NOTE.ref).tagName).toBe('SPAN')
  const url = within(list).getByRole('link', { name: 'Rollout plan' })
  expect(url.getAttribute('href')).toBe(EPIC_URL.ref)
  expect(url.getAttribute('target')).toBe('_blank')
  expect(within(list).getAllByRole('listitem').map((li) => li.querySelector('.ev-role')!.textContent)).toEqual(['Design', 'Plan'])
  expect(within(docsSection()).queryByText('No docs linked.')).toBeNull()
})

it('test_epic_note_links_stay_plain_text_without_a_vault', async () => {
  stubApi({ '/api/health': { principal: 'me' }, '/api/epics/DEMO-E1': { ...detail(), docs: [EPIC_NOTE] }, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const list = within(docsSection()).getByRole('list', { name: 'Doc links' })
  expect(within(list).getByText(EPIC_NOTE.title).tagName).toBe('SPAN')
  expect(within(list).getByText(EPIC_NOTE.ref).tagName).toBe('SPAN')
  expect(document.querySelector('a[href^="obsidian:"]')).toBeNull()
})

it('test_epic_without_doc_links_still_says_no_docs', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), docs: [] }, '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(within(docsSection()).getByText('No docs linked.')).toBeTruthy()
  expect(within(docsSection()).queryByRole('list', { name: 'Doc links' })).toBeNull()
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

it('test_next_step_is_worked_out_from_the_tasks_and_links_where_to_act', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Start-when decision only.',
    next_up: { kind: 'ask', task_key: 'DEMO-4', title: 'Approve the copy',
      ask: { kind: 'question', text: 'Ship the new copy?', url: null, ref: null, source: null } } } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const line = document.querySelector('.td-next')!
  expect(line.textContent).toBe('Next step Answer DEMO-4: Ship the new copy?')
  expect(line.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-4')
  expect(screen.queryByText(/Start-when decision only/)).toBeNull()
})

it('test_no_next_step_line_when_there_is_nothing_to_say_even_with_a_stored_line', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Start-when decision only.',
    next_up: null } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(document.querySelector('.td-next')).toBeNull()
  expect(screen.queryByText(/Next step/)).toBeNull()
  expect(screen.queryByText(/Start-when decision only/)).toBeNull()
})

it('test_next_step_from_an_older_server_without_next_up_shows_no_line', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic, next_step: 'Hand-written.' } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  expect(document.querySelector('.td-next')).toBeNull()
})

it('test_next_step_line_is_one_line_wide_two_on_the_phone_with_the_whole_text_on_hover', async () => {
  stubApi({ '/api/epics/DEMO-E1': { ...detail(), epic: { ...detail().epic,
    next_up: { kind: 'in_progress', task_key: 'DEMO-2', title: 'Build the form', ask: null } } } })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('T-todo')
  const a = document.querySelector('.td-next a')!
  expect(a.getAttribute('title')).toBe('DEMO-2 in progress: Build the form')
  // One line on a wide page, two on the phone; the whole line is the link's title and the task page it opens.
  expect(phoneCss).toMatch(/\.td-next\s*\{[^}]*-webkit-line-clamp:\s*1;/)
  expect(phoneCss).toMatch(/@media \(max-width: 640px\) \{\s*\/\*[^*]*\*\/\s*\.td-next \{ -webkit-line-clamp: 2;/)
})
