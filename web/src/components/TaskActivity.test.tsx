import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import TaskActivity from './TaskActivity'
import type { ActivityRow } from '../types'

afterEach(cleanup)

const ev = (id: number, kind: string, payload: Record<string, unknown>, extra: Record<string, unknown> = {}): ActivityRow => ({
  type: 'event', id, at: 100, actor: 'hermes', via: 'api', kind, payload, ...extra,
} as ActivityRow)

const show = (rows: ActivityRow[], repos = 1) =>
  render(<TaskActivity rows={rows} total={rows.length} repos={repos} />)
const line = (row: Element) => row.querySelector('.act-line') as HTMLButtonElement

it('test_row_says_what_changed_in_plain_words_without_an_actor_line', () => {
  const { container } = show([ev(1, 'task.updated', { waiting_on: { from: 'human:owner', to: 'agent:hermes' } },
    { actor: 'github-sync-1794502819' })])
  const row = container.querySelector('.act-row')!
  expect(line(row).textContent).toBe('Waiting on: you → Hermes')
  // A connector's row: an icon, no name tag and no actor line.
  expect(row.querySelector('.act-tag')).toBeNull()
  expect(row.querySelector('.act-icon')).toBeTruthy()
  expect(row.textContent).not.toContain('GitHub sync')
})

it('test_each_row_is_one_line_and_opens_in_full', async () => {
  const text = 'a'.repeat(190) + ' ' + 'tail-words '.repeat(10)
  const { container } = show([ev(1, 'task.message_queued', { kind: 'send_back', runner: 'hermes', message: 2 },
    { actor: 'owner@example.com', message: { kind: 'send_back', text } })])
  const row = container.querySelector('.act-row')!
  const btn = line(row)
  // One line, cut by CSS; the full text is the pointer's title and one tap away.
  expect(row.className).toBe('act-row')
  expect(btn.getAttribute('title')).toContain(text.trim())
  expect(btn.getAttribute('aria-expanded')).toBe('false')
  expect(row.querySelector('.act-detail')).toBeNull()
  await userEvent.click(btn)
  expect(btn.getAttribute('aria-expanded')).toBe('true')
  expect(row.className).toBe('act-row open')
  expect(row.querySelector('.act-detail')!.textContent).toContain(text.trim())
  await userEvent.click(btn)
  expect(row.querySelector('.act-detail')).toBeNull()
})

it('test_link_row_points_at_the_item_when_opened', async () => {
  show([ev(1, 'item.linked', { task_key: 'DEMO-1' }, {
    subject_type: 'item', actor: 'github-sync-1',
    item: { kind: 'change', source: 'github', title: 'fix: retry uploads', url: 'https://github.com/o/r/pull/5', external_id: 'o/r#5' },
  })])
  const btn = screen.getByRole('button', { name: 'PR #5 linked · fix: retry uploads' })
  await userEvent.click(btn)
  const a = screen.getByRole('link', { name: 'Open PR #5' }) as HTMLAnchorElement
  expect(a.href).toBe('https://github.com/o/r/pull/5')
})

it('test_repo_shows_when_prs_span_repos', () => {
  show([ev(1, 'item.created', {}, { item: { kind: 'change', source: 'github', title: 'T', url: null, external_id: 'o/r#5' } })], 2)
  expect(screen.getByRole('button', { name: 'PR o/r#5 opened · T' })).toBeTruthy()
})

it('test_decision_row_keeps_the_whole_answer', () => {
  const { container } = show([{
    type: 'decision', at: 100, id: 4, reply_code: 'D-12', question: 'Ship on Friday?', status: 'answered',
    answer: 'Yes, ship it.', answered_by: 'owner@example.com', task_key: 'DEMO-1', options: [], pick: null, target: null,
    answered_via: 'loopboard', answered_at: 100, outcome_evidence: null,
  } as unknown as ActivityRow])
  const row = container.querySelector('.act-row')!
  expect(line(row).textContent).toBe('D-12 answered · Yes, ship it.')
  // His answer wraps instead of being cut.
  expect(row.className).toBe('act-row wrap')
  expect(within(row as HTMLElement).getByText('You').className).toBe('act-tag act-you')
})

it('test_row_text_is_cut_to_one_line_by_the_stylesheet', async () => {
  const css = (await import('../screens/taskDetail.css?raw')).default.replace(/\s+/g, ' ')
  const rule = (sel: string) => new RegExp(`${sel.replace(/[.]/g, '\\.')} \\{([^}]*)\\}`).exec(css)?.[1] ?? ''
  expect(rule('.act-line')).toMatch(/white-space: nowrap/)
  expect(rule('.act-line')).toMatch(/text-overflow: ellipsis/)
  expect(rule('.act-line')).toMatch(/overflow: hidden/)
  // Opened rows and an answer he gave wrap.
  expect(css).toContain('.act-row.open .act-line, .act-row.wrap .act-line { white-space: normal;')
  // No separate actor line any more.
  expect(css).not.toContain('.td-by { display: block')
})

// ---- Runner progress (slice 2A) ----

const progress = (id: number, at: number, text: string, extra: Record<string, unknown> = {}): ActivityRow => ({
  type: 'progress', id, at, item_id: 3, ref: `e${id}`, by: 'helper', kind: 'comment', text, source: 'orca',
  external_id: '188', item: { source: 'orca', title: 'Content plan', url: 'https://x.test/188', external_id: '188' }, ...extra,
} as ActivityRow)

it('test_progress_row_has_runner_tag', async () => {
  const { container } = show([progress(1, 100, 'Reel scheduled for Thursday 20:00.')])
  const row = container.querySelector('.act-row')!
  expect(row.getAttribute('data-id')).toBe('p1')
  // The runner's sentence as written, on one line, tagged with the runner's name (not You, no icon).
  expect(line(row).textContent).toBe('Reel scheduled for Thursday 20:00.')
  expect(row.className).toBe('act-row')
  const tag = row.querySelector('.act-tag')!
  expect(tag.textContent).toBe('Helper')
  expect(tag.className).toBe('act-tag')
  expect(row.querySelector('.act-icon')).toBeNull()
  // Opened: where it was written, and the link to the runner's record.
  await userEvent.click(line(row))
  expect(row.querySelector('.act-detail')!.textContent).toContain('Comment on Orca item 188 · Content plan')
  expect((screen.getByRole('link', { name: 'Open Orca item 188' }) as HTMLAnchorElement).href).toBe('https://x.test/188')
})

// His own lines on the item (#9) sit with the runner's, tagged You like his other rows; no link (no address).
it('test_his_own_line_is_tagged_you', () => {
  const { container } = show([
    progress(2, 200, 'Push now (D-12)', { by: 'human:owner', ref: 'answer:e2', item: { source: 'orca', title: 'Content plan', url: null, external_id: '188' } }),
    progress(1, 100, 'Queued the push.'),
  ])
  const [bot, his] = [...container.querySelectorAll('.act-row')]  // oldest first
  expect(line(his).textContent).toBe('Push now (D-12)')
  expect(his.querySelector('.act-tag')!.className).toBe('act-tag act-you')
  expect(his.querySelector('.act-tag')!.textContent).toBe('You')
  expect(bot.querySelector('.act-tag')!.textContent).toBe('Helper')
  expect(his.querySelector('a')).toBeNull()
})

it('test_progress_row_kinds_read_plainly', async () => {
  const { container } = show([
    progress(1, 100, 'Blocked on the API key.', { kind: 'blocked', by: 'coder', source: 'kanban', external_id: 't_9',
      item: { source: 'kanban', title: 'Wire uploads', url: null, external_id: 't_9' } }),
  ])
  const row = container.querySelector('.act-row')!
  expect(row.querySelector('.act-tag')!.textContent).toBe('Coder')
  await userEvent.click(line(row))
  expect(row.querySelector('.act-detail')!.textContent).toContain('Blocked on Card t_9 · Wire uploads')
})

it('test_show_sync_changes_loads_all', async () => {
  const onSync = vi.fn()
  const rows = [ev(1, 'task.created', {})]
  const { rerender } = render(<TaskActivity rows={rows} total={1} syncHidden={3} onSyncChanges={onSync} />)
  const act = screen.getByRole('region', { name: 'Activity' })
  const btn = within(act).getByRole('button', { name: 'Show sync changes (3 hidden)' })
  // At the foot of the panel, after the log.
  expect(act.lastElementChild!.contains(btn)).toBe(true)
  await userEvent.click(btn)
  expect(onSync).toHaveBeenCalledWith(true)
  rerender(<TaskActivity rows={rows} total={1} syncHidden={3} showingSync onSyncChanges={onSync} />)
  await userEvent.click(within(act).getByRole('button', { name: 'Hide sync changes' }))
  expect(onSync).toHaveBeenLastCalledWith(false)
})

it('test_no_sync_line_when_nothing_is_hidden', () => {
  render(<TaskActivity rows={[ev(1, 'task.created', {})]} total={1} syncHidden={0} onSyncChanges={() => {}} />)
  expect(screen.queryByRole('button', { name: /sync changes/ })).toBeNull()
})
