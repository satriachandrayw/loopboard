import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, posts, stubApi, taskView } from '../test/api'

beforeEach(() => { clearToken(); mockWidth(390) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

const release = needsRow('release:DEMO', 'release', {
  kind: 'release', id: 1, title: 'Demo: 2 merged, waiting for the release', epic_key: null, question: 'Release Demo to its live branch?',
  reply_code: 'release demo', context: 'first, second', reasons: ['merged, not live'], auto: true,
  items: [
    { ref: 'github:owner/sample#1', title: 'first', url: 'https://example.test/pr/1', project_key: 'DEMO' },
    { ref: 'github:owner/sample#2', title: 'second', url: 'https://example.test/pr/2', project_key: 'DEMO' },
  ],
})
const ROWS = [
  needsRow('DEMO-1', 'decide'),
  needsRow('DEMO-2', 'decide', { question: 'No question recorded yet.', missing_question: true, auto: true, reply_code: 'DEMO-2?' }),
  needsRow('DEMO-3', 'review'),
  release,
  needsRow('DEMO-4', 'confirm', { question: 'The agent says this is done. Is it?', reply_code: null,
    reasons: ['awaiting your confirmation'],
    answer_how: 'Press Confirm done, or tell your agent what is missing.' }),
  needsRow('DEMO-5', 'later'),
  needsRow('DEMO-6', 'later'),
]

it('test_groups_in_order_with_subline', async () => {
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  await screen.findByText('Title DEMO-1')
  expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(
    ['Decide 2', 'Review 1', 'Release 1', 'Confirm 1', 'Later 2'])
  expect(document.querySelector('.top .s')!.textContent).toBe('5 to answer now · 2 later · oldest first in each group')
  const decide = screen.getAllByRole('listitem').slice(0, 2).map((li) => li.textContent)
  expect(decide[0]).toContain('Title DEMO-1')
  expect(decide[1]).toContain('Title DEMO-2')
})

it('test_answer_opens_context_and_how_in_the_row', async () => {
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  expect(li.querySelector('.nr-by')!.textContent).toMatch(/^Decide · /)
  expect(li.querySelector('.q')!.textContent).toBe('Question DEMO-1?')
  expect(li.querySelector('.ctx')!.textContent).toBe('Context DEMO-1.')
  expect(li.querySelector('.how')!.textContent).toContain('Reply to your agent:')
  expect(li.querySelector('.code')!.textContent).toBe('go DEMO-1')
  expect(li.querySelector('.meta')!.textContent).toBe('task DEMO-1 · DEMO-E1')
  const more = within(li).getByText('Context and details ›')
  expect(more.getAttribute('href')).toBe('#/task/DEMO-1/title-demo-1')
  expect(screen.getByText('Title DEMO-1').closest('a')!.getAttribute('href')).toBe('#/task/DEMO-1/title-demo-1')
  expect(within(li).queryByText('No question recorded')).toBeNull()
  const missing = openRow(screen.getByText('Title DEMO-2').closest('li')!)
  expect(within(missing).getByText('No question recorded')).toBeTruthy()
})

it('test_copy_copies_reply_code', async () => {
  const writeText = vi.fn(async () => {})
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  const btn = within(li).getByRole('button', { name: 'Copy go DEMO-1' })
  expect(btn.textContent).toBe('Copy')
  vi.useFakeTimers({ shouldAdvanceTime: true })
  fireEvent.click(btn)
  await waitFor(() => expect(btn.textContent).toBe('Copied'))
  expect(writeText).toHaveBeenCalledWith('go DEMO-1')
  vi.advanceTimersByTime(2100)
  await waitFor(() => expect(btn.textContent).toBe('Copy'))
})

it('test_later_collapsed_with_count', async () => {
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  await screen.findByText('Title DEMO-1')
  expect(screen.queryByText('Title DEMO-5')).toBeNull()
  const toggle = screen.getByRole('button', { name: /DEMO-5 Title DEMO-5 · DEMO-6 Title DEMO-6/ })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(toggle)
  expect(screen.getByText('Title DEMO-5')).toBeTruthy()
})

it('test_only_later_rows', async () => {
  stubApi({ '/api/needs-you': ROWS.slice(5) })
  render(<NeedsYou />)
  await screen.findByText('Later')
  expect(document.querySelector('.top .s')!.textContent).toBe('0 to answer now · 2 later · oldest first in each group')
  expect(screen.queryByText('Title DEMO-5')).toBeNull()
})

it('test_empty_keeps_current_empty_state', async () => {
  stubApi({ '/api/needs-you': [] })
  render(<NeedsYou />)
  await screen.findByText('Nothing needs you right now.')
  expect(screen.queryAllByRole('heading', { level: 2 })).toHaveLength(0)
})

it('test_release_row_expands_to_items', async () => {
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  const li = (await screen.findByText('Demo release')).closest('li')!
  expect(li.querySelector('.nr-by')!.textContent).toBe('Release · oldest merged 1 Jan')
  expect(li.querySelector('.nr-main .q')!.textContent).toBe('2 merged, waiting for the release')
  expect(within(li).queryByRole('link', { name: 'first' })).toBeNull()
  await userEvent.click(within(li).getByRole('button', { name: 'Review' }))
  expect(within(li).getByText('Release Demo to its live branch?')).toBeTruthy()
  expect(li.querySelector('.code')!.textContent).toBe('release demo')
  const a = within(li).getByRole('link', { name: 'first' })
  expect(a.getAttribute('href')).toBe('https://example.test/pr/1')
  expect(a.getAttribute('target')).toBe('_blank')
  expect(a.getAttribute('rel')).toBe('noopener noreferrer')
  expect(within(li).getByRole('link', { name: 'second' })).toBeTruthy()
})

it('test_confirm_row_calls_confirm_done', async () => {
  let confirmed = false
  const f = stubApi({
    '/api/needs-you': () => (confirmed ? ROWS.filter((r) => r.ref !== 'DEMO-4') : ROWS),
    'POST /api/tasks/DEMO-4/confirm-done': () => { confirmed = true; return {} },
  })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-4')).closest('li')!
  expect(li.querySelector('.code')).toBeNull()
  await userEvent.click(within(li).getByRole('button', { name: 'Confirm done' }))
  await waitFor(() => expect(posts(f)).toEqual([{ url: '/api/tasks/DEMO-4/confirm-done', body: {} }]))
  await waitFor(() => expect(screen.queryByText('Title DEMO-4')).toBeNull())
})

it('test_desktop_split_shows_selected_row_detail', async () => {
  mockWidth(1280)
  stubApi({
    '/api/needs-you': ROWS,
    '/api/tasks/DEMO-3': {
      ...taskView(3, 'review', { summary: 'Title DEMO-3', description: 'Full context.', waiting_on: 'human:owner' }),
      merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [],
      epic_next_step: 'Hand-written line.',
      epic_next_up: { kind: 'in_progress', task_key: 'DEMO-7', title: 'Write the plan.', ask: null },
      ask: { ask_kind: 'review', question: 'Question DEMO-3?', answer_how: 'Reply to your agent:', reply_code: 'go DEMO-3',
        auto: false, missing_question: false },
    },
  })
  render(<NeedsYou selected="DEMO-3" />)
  const pane = await waitFor(() => document.querySelector('.split .r')!)
  await within(pane as HTMLElement).findByText('Full context.')
  expect(within(pane as HTMLElement).getByRole('region', { name: 'Your answer' })).toBeTruthy()
  // The Details panel sits on the page (loopboard#55): All details opens the rest in place.
  const details = within(pane as HTMLElement).getByRole('region', { name: 'Details' })
  await userEvent.click(within(details).getByRole('button', { name: /^All details/ }))
  expect(within(details).getByText('DEMO-7 in progress: Write the plan.')).toBeTruthy()
  const sel = document.querySelector('.split .l .card.sel')!
  expect(sel.textContent).toContain('Title DEMO-3')
  expect(screen.getAllByText('Title DEMO-1')[0].closest('a')!.getAttribute('href')).toBe('#/inbox?tab=needs&sel=DEMO-1')
  expect(document.querySelector('.collapsed')!.textContent).toBe('▸ 2 not due yet')
})

it('test_desktop_release_detail_lists_items', async () => {
  mockWidth(1280)
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou selected="release:DEMO" />)
  await screen.findAllByText('Demo: 2 merged, waiting for the release')
  const pane = document.querySelector('.split .r') as HTMLElement
  expect(within(pane).getByText('Your answer')).toBeTruthy()
  expect(within(pane).getByRole('link', { name: 'second' }).getAttribute('target')).toBe('_blank')
})

it('test_stored_confirm_kind_without_flag_shows_its_code_not_the_button', async () => {
  stubApi({ '/api/needs-you': [needsRow('DEMO-7', 'confirm', { reply_code: 'ok DEMO-7' })] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-7')).closest('li')!
  openRow(li)
  expect(li.querySelector('.nr-by')!.textContent).toMatch(/^Confirm · /)
  expect(li.querySelector('.code')!.textContent).toBe('ok DEMO-7')
  expect(within(li).queryByRole('button', { name: 'Confirm done' })).toBeNull()
})

it('test_copy_failure_says_so_for_two_seconds', async () => {
  const writeText = vi.fn(async () => { throw new Error('denied') })
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
  stubApi({ '/api/needs-you': ROWS })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-1')).closest('li')!
  openRow(li)
  const btn = within(li).getByRole('button', { name: 'Copy go DEMO-1' })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  fireEvent.click(btn)
  await waitFor(() => expect(btn.textContent).toBe('Copy failed'))
  vi.advanceTimersByTime(2100)
  await waitFor(() => expect(btn.textContent).toBe('Copy'))
})

it('test_epic_row_links_to_epic', async () => {
  stubApi({ '/api/needs-you': [needsRow('DEMO-E2', 'decide', { kind: 'epic', id: 2, epic_key: 'DEMO-E2', title: 'Spec sign-off' })] })
  render(<NeedsYou />)
  const title = await screen.findByText('Spec sign-off')
  expect(title.closest('a')!.getAttribute('href')).toBe('#/epic/DEMO-E2/spec-sign-off')
  const li = openRow(title.closest('li')!)
  expect(li.querySelector('.nr-live')!.textContent).toBe('· epic')
  expect(li.querySelector('.meta')!.textContent).toBe('epic DEMO-E2')
  expect(within(li).getByRole('link', { name: 'Context and details ›' }).getAttribute('href')).toBe('#/epic/DEMO-E2/spec-sign-off')
})

it('test_desktop_split_has_one_main', async () => {
  mockWidth(1280)
  stubApi({ '/api/needs-you': ROWS, '/api/tasks/DEMO-1': {
    ...taskView(1, 'todo', { summary: 'Title DEMO-1', description: 'Task context.' }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [], ask: null } })
  render(<NeedsYou selected="DEMO-1" />)
  await screen.findByText('Task context.')
  expect(document.querySelectorAll('main')).toHaveLength(1)
  expect(document.querySelector('.split .r > section.task-detail')).toBeTruthy()
})

it('test_loading_text_before_data', async () => {
  stubApi({ '/api/needs-you': () => new Promise(() => {}) })
  render(<NeedsYou />)
  expect(screen.queryByText('0 items waiting on you · oldest first')).toBeNull()
  expect(await screen.findByText('Loading…')).toBeTruthy()
  expect(screen.queryByText('0 items waiting on you · oldest first')).toBeNull()
})

it('test_a_row_with_a_source_url_links_out_to_answer_there', async () => {
  stubApi({ '/api/needs-you': [
    needsRow('DEMO-7', 'decide', { question: 'What should card t_abc12345 do next?', reply_code: 't_abc12345: <answer>',
      url: 'https://kanban.example/t_abc12345' }),
    needsRow('DEMO-8', 'decide'),
  ] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-7')).closest('li')!
  openRow(li)
  const link = within(li).getByRole('link', { name: 'Open at the source ↗' })
  expect(link.getAttribute('href')).toBe('https://kanban.example/t_abc12345')
  expect(link.getAttribute('target')).toBe('_blank')
  const other = openRow(screen.getByText('Title DEMO-8').closest('li')!)
  expect(within(other).queryByRole('link', { name: 'Open at the source ↗' })).toBeNull()
})

// loopboard#105: a "done" row says what was done and what proves it, or that nothing does.
const done = (proof: unknown) => needsRow('DEMO-4', 'confirm', { question: 'The agent says this is done. Is it?', reply_code: null, auto: true,
  reasons: ['awaiting your confirmation'], answer_how: 'Press Confirm done.', proof })

it('test_a_done_row_without_proof_says_so', async () => {
  stubApi({ '/api/needs-you': [done({ criteria: ['One', 'Two', 'Three', 'Four', 'Five'], note: null, links: [] })] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Title DEMO-4')).closest('li')!
  expect(within(li).getByText('No proof is linked')).toBeTruthy()
  expect(within(li).getByText('Nothing written here')).toBeTruthy()
  expect(within(li).getByText('Four')).toBeTruthy()
  expect(within(li).queryByText('Five')).toBeNull()
  expect(within(li).getByText('and 1 more on the task')).toBeTruthy()
  expect(within(li).getByRole('button', { name: 'Confirm done' })).toBeTruthy()
})

it('test_a_done_row_links_its_proof', async () => {
  stubApi({ '/api/needs-you': [done({ criteria: [], check: 'Count the list.', note: { text: 'Counted: 12 left.', at: 1 },
    links: [{ kind: 'url', title: 'Report', ref: 'https://example.test/r' }, { kind: 'note', title: 'Vault note', ref: 'Notes/x' }] })] })
  render(<NeedsYou />)
  expect((await screen.findByRole('link', { name: 'Report ↗' })).getAttribute('href')).toBe('https://example.test/r')
  expect(screen.getByText('Vault note').closest('a')).toBeNull()
  expect(screen.getByText(/^Counted: 12 left\. \(/)).toBeTruthy()
  expect(screen.getByText('Count the list.')).toBeTruthy()
  expect(screen.queryByText('No proof is linked')).toBeNull()
})

it('test_a_later_row_names_the_task_it_waits_for', async () => {
  stubApi({ '/api/needs-you': [needsRow('DEMO-5', 'later', { waits_for: [{ key: 'DEMO-1', summary: 'Playtest' }] })] })
  render(<NeedsYou />)
  fireEvent.click(await screen.findByRole('button', { name: /DEMO-5 Title DEMO-5, after DEMO-1$/ }))
  expect(screen.getByRole('link', { name: 'DEMO-1' }).getAttribute('href')).toBe('#/task/DEMO-1')
  expect(document.querySelector('.nr-after')!.textContent).toBe('Waits for DEMO-1 Playtest')
})

// A question its agent marked as optional (loopboard#122).
it('test_optional_rows_say_so_and_the_folded_line_stays_true', async () => {
  const optional = { optional: true, waiting_on: null, reasons: ['optional question'] }
  stubApi({ '/api/needs-you': [ROWS[0], needsRow('DEMO-5', 'later'), needsRow('DEMO-6', 'later', { waits_for: [{ key: 'DEMO-1', summary: 'Playtest' }] }),
    needsRow('DEMO-7', 'later', optional), needsRow('DEMO-8', 'later', optional)] })
  render(<NeedsYou />)
  const toggle = await screen.findByRole('button', { name: '▸ 1 waiting for other work · 1 not due yet · 2 optional' })
  expect(document.querySelector('.top .s')!.textContent).toBe('1 to answer now · 4 later · oldest first in each group')
  fireEvent.click(toggle)
  const li = screen.getByText('Question DEMO-7?').closest('li')!
  expect(li.querySelector('.nr-by.quiet')!.textContent).toMatch(/^Optional · /)
  openRow(li)
  expect(within(li).getByText('Optional: no work waits for this answer.')).toBeTruthy()
  const later = screen.getByText('Question DEMO-5?').closest('li')!
  expect(later.querySelector('.nr-by.quiet')!.textContent).not.toContain('Optional')
  expect(screen.getByText('Question DEMO-1?').closest('li')!.querySelector('.nr-by.quiet')).toBeNull()
})
