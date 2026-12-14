import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import TaskActivity from './TaskActivity'
import type { ActivityRow } from '../types'

afterEach(cleanup)

const ev = (id: number, kind: string, payload: Record<string, unknown>, extra: Record<string, unknown> = {}): ActivityRow => ({
  type: 'event', id, at: 100, actor: 'hermes', via: 'api', kind, payload, ...extra,
} as ActivityRow)

const show = (rows: ActivityRow[]) =>
  render(<TaskActivity rows={rows} total={rows.length} offset={0} limit={10} onPage={() => {}} />)

it('test_row_says_what_changed_and_who_in_plain_words', () => {
  const { container } = show([ev(1, 'task.updated', { waiting_on: { from: 'human:owner', to: 'agent:hermes' } },
    { actor: 'github-sync-1794502819' })])
  const row = container.querySelector('.td-log li') as HTMLElement
  expect(within(row).getByText('Waiting on: you → Hermes')).toBeTruthy()
  expect(row.textContent).toContain('GitHub sync')
  expect(row.textContent).not.toContain('github-sync-1794502819')
})

it('test_long_text_shows_200_characters_then_expands', async () => {
  const text = 'a'.repeat(190) + ' ' + 'tail-words '.repeat(10)
  show([ev(1, 'task.message_queued', { kind: 'send_back', runner: 'hermes', message: 2 },
    { message: { kind: 'send_back', text } })])
  const body = document.querySelector('.td-text-body') as HTMLElement
  expect(body.textContent).toBe(text.slice(0, 200) + '…')
  await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
  expect(body.textContent).toBe(text)
  await userEvent.click(screen.getByRole('button', { name: 'Show less' }))
  expect(body.textContent).toBe(text.slice(0, 200) + '…')
})

it('test_short_text_has_no_expand_button', () => {
  show([ev(1, 'task.message_acted', { message: 2, reply: 'Fixed in #9.' })])
  expect(screen.getByText('Fixed in #9.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Show all' })).toBeNull()
})

it('test_link_row_points_at_the_item', () => {
  show([ev(1, 'item.linked', { task_key: 'DEMO-1' }, {
    subject_type: 'item',
    item: { source: 'github', title: 'fix: retry uploads', url: 'https://github.com/o/r/pull/5', external_id: 'o/r#5' },
  })])
  const a = screen.getByRole('link', { name: 'Linked GitHub PR o/r#5: fix: retry uploads' }) as HTMLAnchorElement
  expect(a.href).toBe('https://github.com/o/r/pull/5')
})

it('test_decision_row_shows_the_answer_text', () => {
  show([{
    type: 'decision', at: 100, id: 4, reply_code: 'D-12', question: 'Ship on Friday?', status: 'answered',
    answer: 'Yes, ship it.', answered_by: 'owner@example.com', task_key: 'DEMO-1', options: [], pick: null, target: null,
    answered_via: 'loopboard', answered_at: 100, outcome_evidence: null,
  } as unknown as ActivityRow])
  expect(screen.getByText('Decision D-12 answered')).toBeTruthy()
  expect(screen.getByText('Yes, ship it.')).toBeTruthy()
  expect(document.querySelector('.td-log li')!.textContent).toContain('you')
})
