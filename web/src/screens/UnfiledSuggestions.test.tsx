import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Unfiled from './Unfiled'
import { nowSeconds } from '../format'
import { clearToken } from '../token'
import { json, PROJECTS, posts, stubApi, urls } from '../test/api'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const ago = (hours: number) => nowSeconds() - hours * 3600
const item = (id: number, title: string) => ({
  id, source: 'github', external_id: `acme/app#${id}`, title, url: `https://x.test/${id}`, owner: null,
  waiting_on: 'human:owner', last_activity_at: ago(id), project_key: 'DEMO', status_category: 'review',
  category: 'review', merged_at: null, live_at: null,
})
const ROWS = [item(1, 'ERP screens keep header and filters'), item(2, 'Unrelated PR')]
const sugg = (id: number, itemId: number, rank: number, key: string, title: string, sure = false) => ({
  id, item_id: itemId, project_key: 'DEMO', target_key: key, target_title: title, target_epic_key: 'DEMO-E1',
  score: sure ? 0.78 : 0.42, rank, sure, reasons: ['title words: erp, filter, header, keep (+3)'],
})
const SUGGESTIONS = {
  items: [sugg(7, 1, 1, 'DEMO-12', 'Demo ERP: screens keep header and filters while loading', true),
    sugg(8, 1, 2, 'DEMO-9', 'ERP stock screen')],
  tasks: [{ id: 9, task_key: 'DEMO-12', task_summary: 'Demo ERP: screens keep header and filters', project_key: 'DEMO',
    target_key: 'DEMO-E1', target_title: 'ERP inside the admin portal', score: 1, rank: 1, sure: true,
    reasons: ["'erp' is in the epic title; 5 of the 5 tasks with it are in this epic"] }],
  auto: [{ id: 11, subject_type: 'item', score: 0.93, reasons: ['title words: phase, 3a'], filed_at: ago(1),
    item_id: 40, title: 'Phase 3A lookups', url: 'https://x.test/40', task_key: null, project_key: 'DEMO',
    target_key: 'DEMO-19', target_title: 'Build phase 3A' },
  { id: 12, subject_type: 'task', score: 1, reasons: [], filed_at: ago(2), item_id: null,
    title: 'Voucher discounts at checkout', url: null, task_key: 'DEMO-25', project_key: 'DEMO',
    target_key: 'DEMO-E2', target_title: 'Checkout fixes' }],
}
const routes = (extra: Record<string, unknown> = {}) => ({
  '/api/unfiled': ROWS, '/api/projects': PROJECTS, '/api/board': { columns: [] },
  '/api/filing-suggestions': SUGGESTIONS, ...extra,
})
const row = (title: string) => screen.getByText(title).closest('li')!

it('test_row_shows_its_best_suggestion', async () => {
  stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('ERP screens keep header and filters')
  const r = row('ERP screens keep header and filters')
  const s = await within(r).findByRole('group', { name: 'Suggested task' })
  expect(s.textContent).toContain('DEMO-12')
  expect(s.textContent).toContain('Demo ERP: screens keep header and filters while loading')
  expect(within(s).getByText('sure')).toBeTruthy()
  expect(within(s).getByRole('button', { name: 'File to DEMO-12' })).toBeTruthy()
  expect(within(s).getByRole('button', { name: 'Not this' })).toBeTruthy()
  expect(within(row('Unrelated PR')).queryByRole('group', { name: 'Suggested task' })).toBeNull()
})

it('test_file_to_suggestion_accepts_and_removes_the_row', async () => {
  const f = stubApi(routes({ 'POST /api/filing-suggestions/7/accept': { id: 7, state: 'accepted' } }))
  render(<Unfiled />)
  await screen.findByText('ERP screens keep header and filters')
  await userEvent.click(await screen.findByRole('button', { name: 'File to DEMO-12' }))
  await waitFor(() => expect(screen.queryByText('ERP screens keep header and filters')).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/7/accept'])
})

it('test_not_this_dismisses_and_shows_the_next_match', async () => {
  const f = stubApi(routes({ 'POST /api/filing-suggestions/7/dismiss': { id: 7, state: 'dismissed' } }))
  render(<Unfiled />)
  await screen.findByText('ERP screens keep header and filters')
  const r = row('ERP screens keep header and filters')
  await userEvent.click(await within(r).findByRole('button', { name: 'Not this' }))
  expect(await within(r).findByRole('button', { name: 'File to DEMO-9' })).toBeTruthy()
  expect(within(r).queryByText('sure')).toBeNull()
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/7/dismiss'])
})

it('test_tasks_without_an_epic_section', async () => {
  const f = stubApi(routes({ 'POST /api/filing-suggestions/9/accept': { id: 9, state: 'accepted' } }))
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Tasks without an epic' })
  expect(sec.textContent).toContain('DEMO-12')
  expect(sec.textContent).toContain('DEMO-E1 · ERP inside the admin portal')
  expect(within(sec).getByRole('link', { name: 'DEMO-12' }).getAttribute('href')).toBe('#/task/DEMO-12')
  await userEvent.click(within(sec).getByRole('button', { name: 'File to DEMO-E1' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Tasks without an epic' })).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/9/accept'])
})

it('test_filed_automatically_lists_and_undoes', async () => {
  const f = stubApi(routes({ 'POST /api/filing-suggestions/11/undo': { id: 11, state: 'undone' } }))
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Filed automatically' })
  const first = within(sec).getByText('Phase 3A lookups').closest('li')!
  expect(first.textContent).toContain('DEMO-19 · Build phase 3A')
  expect(first.textContent).toContain('93%')
  const second = within(sec).getByText('Voucher discounts at checkout').closest('li')!
  expect(second.textContent).toContain('DEMO-25')
  expect(second.textContent).toContain('DEMO-E2 · Checkout fixes')
  await userEvent.click(within(first).getByRole('button', { name: 'Undo' }))
  await waitFor(() => expect(within(sec).queryByText('Phase 3A lookups')).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/11/undo'])
})

it('test_undo_refused_shows_why', async () => {
  stubApi(routes({ 'POST /api/filing-suggestions/11/undo': () => json({ detail: 'the item was moved since' }, 409) }))
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Filed automatically' })
  await userEvent.click(within(within(sec).getByText('Phase 3A lookups').closest('li')!).getByRole('button', { name: 'Undo' }))
  expect((await screen.findByRole('alert')).textContent).toContain('was moved since')
})

it('test_suggestions_follow_the_project_filter', async () => {
  window.location.hash = '#/inbox?tab=unfiled&project=DEMO'
  const f = stubApi(routes())
  render(<Unfiled />)
  await screen.findByText('ERP screens keep header and filters')
  await waitFor(() => expect(urls(f)).toContain('/api/filing-suggestions?project=DEMO'))
})

it('test_no_suggestions_reads_cleanly', async () => {
  stubApi(routes({ '/api/filing-suggestions': [] }))
  render(<Unfiled />)
  await screen.findByText('ERP screens keep header and filters')
  expect(screen.queryByRole('group', { name: 'Suggested task' })).toBeNull()
  expect(screen.queryByRole('region', { name: 'Filed automatically' })).toBeNull()
  expect(screen.queryByRole('region', { name: 'Tasks without an epic' })).toBeNull()
})

// The filing reader's kinds (docs/design-filing-reader.md).
const read = (id: number, type: string, key: string, title: string, rank = 1) => ({
  id, task_key: 'DEMO-30', task_summary: 'Basket hides the size', project_key: 'DEMO', target_type: type, by_reader: true,
  target_key: key, target_title: title, score: 0.6, rank, sure: false, reasons: ['It is about the basket.', 'the two checks disagree'],
})
const only = (extra: object) => routes({ '/api/unfiled': [], '/api/filing-suggestions': { items: [], tasks: [], auto: [], proposals: [], ...extra } })

it('test_the_best_two_epics_are_one_tap_each', async () => {
  const f = stubApi({ ...only({ tasks: [read(1, 'epic', 'DEMO-E1', 'Basket'), read(2, 'epic', 'DEMO-E2', 'Search', 2)] }),
    'POST /api/filing-suggestions/2/accept': { id: 2, state: 'accepted' } })
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Tasks without an epic' })
  expect(within(sec).getByText(/It is about the basket/)).toBeTruthy()
  expect(within(sec).getByRole('button', { name: 'File to DEMO-E1' })).toBeTruthy()
  await userEvent.click(within(sec).getByRole('button', { name: 'File to DEMO-E2' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Tasks without an epic' })).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/2/accept'])
})

it('test_neither_dismisses_both', async () => {
  const f = stubApi({ ...only({ tasks: [read(1, 'epic', 'DEMO-E1', 'Basket'), read(2, 'epic', 'DEMO-E2', 'Search', 2)] }),
    'POST /api/filing-suggestions/1/dismiss': { id: 1 }, 'POST /api/filing-suggestions/2/dismiss': { id: 2 } })
  render(<Unfiled />)
  await userEvent.click(await screen.findByRole('button', { name: 'Neither' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Tasks without an epic' })).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/1/dismiss', '/api/filing-suggestions/2/dismiss'])
})

it('test_each_kind_says_what_the_tap_does', async () => {
  stubApi(only({ tasks: [read(1, 'task', 'DEMO-9', 'Sizes in the basket'), read(2, 'note', 'designs/Basket - Design.md', 'Basket - Design'),
    read(3, 'project', 'SITE', 'Site')] }))
  render(<Unfiled />)
  expect(await screen.findByRole('button', { name: 'Merge into DEMO-9' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Link the note' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Move to SITE' })).toBeTruthy()
})

it('test_a_filing_of_each_kind_is_named_and_can_be_undone', async () => {
  const auto = (id: number, subject: string, type: string, key: string, title: string) => ({ id, subject_type: subject, target_type: type, by_reader: true,
    score: 0.9, reasons: ['x'], filed_at: ago(1), item_id: null, title: 'Basket hides the size', url: null, task_key: 'DEMO-30', project_key: 'DEMO',
    target_key: key, target_title: title })
  const f = stubApi({ ...only({ auto: [auto(1, 'task', 'task', 'DEMO-9', 'Sizes'), auto(2, 'task', 'note', 'designs/B.md', 'Basket - Design'),
    auto(3, 'item', 'epic', 'DEMO-E1', 'Basket')] }), 'POST /api/filing-suggestions/2/undo': { id: 2, state: 'undone' } })
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Filed automatically' })
  for (const words of ['Merged into', 'Linked the design note', 'New task in epic']) expect(within(sec).getByText(words)).toBeTruthy()
  await userEvent.click(within(within(sec).getByText('Basket - Design').closest<HTMLElement>('.sugg-done')!).getByRole('button', { name: 'Undo' }))
  await waitFor(() => expect(within(sec).queryByText('Basket - Design')).toBeNull())
  expect(posts(f).map((p) => p.url)).toEqual(['/api/filing-suggestions/2/undo'])
})

it('test_a_new_epic_waits_for_the_owner', async () => {
  const p = { id: 4, project_key: 'MUSEUM', project_name: 'Museum', new_project: true, title: 'First rooms', goal: 'Visitors see old shoes.',
    why: 'All are rooms.', members: [{ key: 'DEMO-5', summary: 'Room 1' }, { key: 'DEMO-6', summary: 'Room 2' }, { key: 'DEMO-7', summary: 'Room 3' }] }
  const f = stubApi({ ...only({ proposals: [p] }), 'POST /api/filing-proposals/4/dismiss': { id: 4, state: 'dismissed' } })
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'New epics to decide' })
  expect(within(sec).getByText('Also makes the project Museum (MUSEUM).')).toBeTruthy()
  expect(within(sec).getByRole('button', { name: 'Make the epic with 3 tasks' })).toBeTruthy()
  await userEvent.click(within(sec).getByRole('button', { name: 'No epic' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'New epics to decide' })).toBeNull())
  expect(posts(f).map((x) => x.url)).toEqual(['/api/filing-proposals/4/dismiss'])
})

it('test_work_that_fits_no_epic_is_one_tap', async () => {
  const f = stubApi({ ...only({ tasks: [{ ...read(1, 'epic', 'DEMO-E1', 'Basket'), score: 0, reasons: ['Upkeep.', 'it may fit no epic'] }] }),
    'PATCH /api/tasks/DEMO-30': { key: 'DEMO-30' } })
  render(<Unfiled />)
  const sec = await screen.findByRole('region', { name: 'Tasks without an epic' })
  expect(within(sec).getByRole('button', { name: 'File to DEMO-E1' })).toBeTruthy()
  await userEvent.click(within(sec).getByRole('button', { name: 'Fits no epic' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Tasks without an epic' })).toBeNull())
  const call = f.mock.calls.find((c) => (c[1] as RequestInit | undefined)?.method === 'PATCH')!
  expect(JSON.parse(String((call[1] as RequestInit).body))).toEqual({ no_epic: true })
})

const about = (id: number, type: string, key: string, title: string) => ({
  id, reply_code: 'D-7', question: 'Which size first?', status: 'open', project_key: 'DEMO', target_type: type, by_reader: true,
  target_key: key, target_title: title, score: 0.6, rank: 1, sure: true, reasons: ['It decides the sizes.'],
})

it('test_an_unsure_question_offers_its_task_before_its_epic', async () => {
  const f = stubApi(routes({ '/api/filing-suggestions': { ...SUGGESTIONS, questions: [about(21, 'epic', 'DEMO-E1', 'Basket'), about(22, 'task', 'DEMO-3', 'Sizes')] },
    'POST /api/filing-suggestions/22/accept': { id: 22, state: 'accepted' } }))
  render(<Unfiled />)
  const s = await screen.findByRole('region', { name: 'What is this question about?' })
  expect(within(s).getAllByRole('button').map((b) => b.textContent)).toEqual(['Link to DEMO-3', 'Link to DEMO-E1', 'Neither'])
  await userEvent.click(within(s).getByRole('button', { name: 'Link to DEMO-3' }))
  await waitFor(() => expect(screen.queryByRole('region', { name: 'What is this question about?' })).toBeNull())
  expect(f.mock.calls.filter((c) => c[1]?.method === 'POST').map((c) => c[0])).toEqual(['/api/filing-suggestions/22/accept'])
})

it('test_a_question_to_place_is_not_nothing_to_file', async () => {
  stubApi(routes({ '/api/unfiled': [], '/api/filing-suggestions': { ...SUGGESTIONS, questions: [about(22, 'task', 'DEMO-3', 'Sizes')] } }))
  render(<Unfiled />)
  await screen.findByRole('region', { name: 'What is this question about?' })
  expect(screen.queryByText('Nothing to file.')).toBeNull()
})

it('test_a_merge_by_hand_has_its_own_list_with_undo', async () => {
  const merged = { id: 30, subject_type: 'task', target_type: 'task', by_hand: true, score: 1, reasons: [], filed_at: ago(1), item_id: null,
    title: 'Sizes', url: null, task_key: 'DEMO-4', project_key: 'DEMO', target_key: 'DEMO-3', target_title: 'Sizes again' }
  stubApi(routes({ '/api/filing-suggestions': { ...SUGGESTIONS, auto: [...SUGGESTIONS.auto, merged] } }))
  render(<Unfiled />)
  const s = await screen.findByRole('region', { name: 'Merged or moved by hand' })
  expect(s.textContent).toContain('DEMO-4')
  expect(within(s).getAllByRole('button', { name: /Undo/ })).toHaveLength(1)
  expect(screen.getByRole('region', { name: 'Filed automatically' }).textContent).not.toContain('DEMO-4')
})
