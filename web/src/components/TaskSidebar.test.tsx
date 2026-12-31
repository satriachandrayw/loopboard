import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import TaskSidebar from './TaskSidebar'
import type { Decision, DocLink, EpicDetailResponse, TaskDetailResponse } from '../types'

afterEach(cleanup)

const dec = (id: number, status: Decision['status'], extra: Partial<Decision> = {}): Decision => ({
  id, reply_code: `D-${id}`, question: `Question ${id}?`, status, task_key: 'DEMO-41', options: [], pick: null, target: null,
  answer: status === 'open' ? null : `Answer ${id}`, answered_by: status === 'open' ? null : 'owner@example.com',
  answered_via: status === 'open' ? null : 'loopboard', answered_at: status === 'open' ? null : 5, outcome_evidence: null, ...extra,
})
const doc = (role: string, title: string, ref = `designs/${title}.md`): DocLink =>
  ({ kind: 'note', ref, title, role, added_by: 'hermes', added_at: 1 })

const task = (extra: Partial<TaskDetailResponse> = {}) => ({
  key: 'DEMO-41', epic_key: 'DEMO-E6', decisions: [], docs: [], epic_docs: [], ...extra,
}) as unknown as TaskDetailResponse
const epic = { key: 'DEMO-E6', title: 'Company risk check', goal: 'A public lookup of companies with a risk read.' } as
  EpicDetailResponse['epic']
const full = () => task({
  decisions: [dec(1, 'answered'), dec(2, 'open'), dec(3, 'done'), dec(4, 'answered'), dec(5, 'moot', { answer: null, answered_by: null })],
  docs: [doc('design', 'Risk Check - Design'), doc('research', 'Field notes')],
  epic_docs: [doc('plan', 'Risk Check - Plan', 'plans/Risk Check - Plan.md')],
})

it('test_sidebar_holds_only_decisions_epic_notes', () => {
  const { container } = render(<TaskSidebar task={full()} epic={epic} notes={null} layout="side" />)
  expect([...container.querySelectorAll('section.panel')].map((s) => s.querySelector('.panel-h h2')!.textContent))
    .toEqual(['Decisions', 'Epic', 'Notes'])
  expect(container.querySelectorAll('section.panel > .panel-h:first-child')).toHaveLength(3)
  const epicPanel = screen.getByRole('region', { name: 'Epic' })
  expect(epicPanel.querySelector('.panel-aside')!.textContent).toBe('E6')
  const a = within(epicPanel).getByRole('link', { name: 'Company risk check' })
  expect(a.getAttribute('href')).toBe('#/epic/DEMO-E6/company-risk-check')
  expect(within(epicPanel).getByText('A public lookup of companies with a risk read.').className).toBe('side-goal')
})

it('test_open_decision_line_is_amber_answered_is_grey', async () => {
  render(<TaskSidebar task={full()} epic={epic} notes={null} layout="side" />)
  const panel = screen.getByRole('region', { name: 'Decisions' })
  expect(panel.querySelector('.panel-aside')!.textContent).toBe('1 open · 3 answered · 1 closed')
  const items = () => [...panel.querySelectorAll('.side-dec')]
  // The open one first, then three shown; the rest behind one line.
  expect(items().map((d) => d.querySelector('.side-dec-code')!.textContent)).toEqual(['D-2', 'D-1', 'D-3'])
  const [open, answered] = items()
  expect(open.querySelector('.side-dec-line')!.textContent).toBe('Open: waiting on you')
  expect(open.querySelector('.side-dec-line')!.className).toContain('tone-you')
  expect(answered.querySelector('.side-dec-line')!.textContent).toBe('You: Answer 1')
  expect(answered.querySelector('.side-dec-line')!.className).not.toContain('tone-you')
  await userEvent.click(within(panel).getByRole('button', { name: '2 more' }))
  expect(items().map((d) => d.querySelector('.side-dec-code')!.textContent)).toEqual(['D-2', 'D-1', 'D-3', 'D-4', 'D-5'])
  expect(items()[4].querySelector('.side-dec-line')!.textContent).toBe('Moot')
  // Read-only: no answer controls in the sidebar.
  expect(panel.querySelectorAll('input, textarea')).toHaveLength(0)
})

it('test_notes_list_task_and_epic_design_and_plan', () => {
  render(<TaskSidebar task={full()} epic={epic} notes={{ vault: 'Vault', prefix: 'wiki' }} layout="side" />)
  const panel = screen.getByRole('region', { name: 'Notes' })
  expect(panel.querySelector('.panel-aside')!.textContent).toBe('2')
  const rows = [...panel.querySelectorAll('.side-note')]
  expect(rows.map((r) => r.querySelector('.side-note-role')!.textContent)).toEqual(['Design', 'Plan'])
  expect(within(panel).getByRole('link', { name: /Risk Check - Plan/ }).getAttribute('href'))
    .toBe('obsidian://open?vault=Vault&file=wiki%2Fplans%2FRisk%20Check%20-%20Plan')
  expect(panel.textContent).not.toContain('Field notes')
  cleanup()
  // Without a vault the title stays plain text.
  render(<TaskSidebar task={full()} epic={epic} notes={null} layout="side" />)
  expect(within(screen.getByRole('region', { name: 'Notes' })).queryByRole('link')).toBeNull()
})

it('test_rows_layout_opens_sheet', async () => {
  render(<TaskSidebar task={full()} epic={epic} notes={null} layout="rows" />)
  const panel = screen.getByRole('region', { name: 'Decisions · Epic · Notes' })
  const rows = within(panel).getAllByRole('button')
  expect(rows.map((r) => r.textContent)).toEqual([
    'DecisionsD-2 open · 3 answered', 'EpicE6 Company risk check', 'NotesDesign · Plan',
  ])
  await userEvent.click(rows[1])
  const sheet = await screen.findByRole('dialog')
  expect(within(sheet).getByRole('region', { name: 'Epic' })).toBeTruthy()
  expect(within(sheet).getByText('A public lookup of companies with a risk read.')).toBeTruthy()
})

it('test_empty_states_named', () => {
  const bare = task({ epic_key: null })
  const { container } = render(<TaskSidebar task={bare} epic={null} notes={null} layout="side" />)
  expect(within(screen.getByRole('region', { name: 'Decisions' })).getByText('No decisions')).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Epic' })).getByText('No epic')).toBeTruthy()
  expect(within(screen.getByRole('region', { name: 'Notes' })).getByText('No notes')).toBeTruthy()
  expect(container.querySelectorAll('.panel-aside')).toHaveLength(0)
  cleanup()
  render(<TaskSidebar task={bare} epic={null} notes={null} layout="rows" />)
  expect(screen.getAllByRole('button').map((r) => r.textContent)).toEqual(['DecisionsNo decisions', 'EpicNo epic', 'NotesNo notes'])
})

it('test_epic_without_its_read_shows_the_key', () => {
  render(<TaskSidebar task={task()} epic={null} notes={null} layout="side" />)
  const panel = screen.getByRole('region', { name: 'Epic' })
  expect(within(panel).getByRole('link', { name: 'DEMO-E6' }).getAttribute('href')).toBe('#/epic/DEMO-E6')
  expect(panel.querySelector('.side-goal')).toBeNull()
})

it('test_an_answer_given_in_loopboard_or_telegram_is_yours', () => {
  const t = task({ decisions: [
    dec(1, 'answered', { answered_by: null, answered_via: 'telegram' }),
    dec(2, 'answered', { answered_by: null, answered_via: null }),
  ] })
  render(<TaskSidebar task={t} epic={epic} notes={null} layout="side" />)
  expect([...document.querySelectorAll('.side-dec-line')].map((l) => l.textContent)).toEqual(['You: Answer 1', 'Answer: Answer 2'])
})

it('test_each_decision_says_where_it_was_asked_and_nothing_when_unknown', () => {
  const t = task({ decisions: [dec(1, 'open', { asked_in: { kind: 'orca_worker', name: 'Build the demo fix' } }), dec(2, 'answered')] })
  render(<TaskSidebar task={t} epic={epic} notes={null} layout="side" />)
  const items = [...screen.getByRole('region', { name: 'Decisions' }).querySelectorAll('.side-dec')]
  expect(within(items[0] as HTMLElement).getByText('Asked by the Orca worker “Build the demo fix”').className).toBe('side-dec-src')
  expect(items[1].querySelector('.side-dec-src')).toBeNull()
})

it('test_an_optional_open_decision_is_counted_apart_and_not_amber', () => {
  render(<TaskSidebar task={task({ decisions: [dec(1, 'open', { optional: true }), dec(2, 'open')] })} epic={epic} notes={null} layout="side" />)
  const panel = screen.getByRole('region', { name: 'Decisions' })
  expect(panel.querySelector('.panel-aside')!.textContent).toBe('1 open · 1 optional')
  const line = within(panel).getByText('Optional: answer it if you want to')
  expect(line.className).not.toContain('tone-you')
  expect(within(panel).getByText('Open: waiting on you')).toBeTruthy()
})

it('test_the_one_line_of_an_optional_decision_does_not_call_it_closed', () => {
  const { container } = render(<TaskSidebar task={task({ decisions: [dec(1, 'open', { optional: true })] })} epic={epic} notes={null} layout="rows" />)
  expect(container.textContent).toContain('1 optional')
  expect(container.textContent).not.toContain('0 closed')
})
