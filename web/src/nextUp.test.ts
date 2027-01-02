import { expect, it } from 'vitest'
import { nextUpLine } from './nextUp'
import type { NextUp } from './types'

const ask = (a: Partial<NonNullable<NextUp['ask']>>, title = 'Pick the launch plan'): NextUp => ({
  kind: 'ask', task_key: 'DEMO-3', title,
  ask: { kind: 'question', text: null, url: null, ref: null, source: null, ...a },
})

it('test_a_question_is_answered_on_its_task', () => {
  expect(nextUpLine(ask({ kind: 'question', text: 'Which plan, A or B?' })))
    .toEqual({ text: 'Answer DEMO-3: Which plan, A or B?', href: '#/task/DEMO-3', external: false })
})

it('test_a_pr_links_to_the_pr_and_names_the_task', () => {
  const pr = ask({ kind: 'pr', text: 'PR #12 waiting for your review', url: 'https://github.com/o/app/pull/12',
    ref: 'o/app#12', source: 'github' }, 'Add the export button')
  expect(nextUpLine(pr)).toEqual({ text: 'Review app#12 for DEMO-3: Add the export button',
    href: 'https://github.com/o/app/pull/12', external: true })
})

it('test_a_pr_with_no_address_goes_to_the_task', () => {
  const pr = ask({ kind: 'pr', text: 'PR #12 waiting for your review', ref: 'o/app#12', source: 'github' })
  expect(nextUpLine(pr).href).toBe('#/task/DEMO-3')
})

it('test_an_item_ask_names_where_to_answer_and_never_shows_an_item_id', () => {
  expect(nextUpLine(ask({ kind: 'input', text: 'Merge PR #238 first?', ref: 'bot#105', source: 'orca' })))
    .toEqual({ text: 'Answer DEMO-3 in Orca: Merge PR #238 first?', href: '#/task/DEMO-3', external: false })
  const bare = nextUpLine(ask({ kind: 'input', text: null, ref: 't_9f2c', source: 'kanban',
    url: 'https://cards.example/t_9f2c' }))
  expect(bare).toEqual({ text: 'Answer DEMO-3 on its Kanban card: Pick the launch plan',
    href: 'https://cards.example/t_9f2c', external: true })
  expect(bare.text).not.toContain('t_9f2c')
})

it('test_work_in_progress_and_work_to_do', () => {
  expect(nextUpLine({ kind: 'in_progress', task_key: 'DEMO-2', title: 'Build the form', ask: null }))
    .toEqual({ text: 'DEMO-2 in progress: Build the form', href: '#/task/DEMO-2', external: false })
  expect(nextUpLine({ kind: 'todo', task_key: 'DEMO-4', title: 'Write the spec', ask: null }))
    .toEqual({ text: 'DEMO-4 is next to do: Write the spec', href: '#/task/DEMO-4', external: false })
})

it('test_a_card_or_an_assigned_issue_is_answered_in_paperclip', () => {
  const url = 'https://paperclip.example.test/issues/OPS-1'
  for (const kind of ['card', 'assigned'] as const) {
    expect(nextUpLine(ask({ kind, text: 'Merge the upload fix?', ref: 'OPS-1', source: 'paperclip', url })))
      .toEqual({ text: 'Answer DEMO-3 in Paperclip: Merge the upload fix?', href: url, external: true })
  }
})

it('test_a_task_that_waits_says_until_when', () => {
  const now = Date.UTC(2027, 0, 2, 5) / 1000 // Sat 2 Jan, 12:00 WIB
  const up: NextUp = { kind: 'in_progress', task_key: 'DEMO-3', title: 'Count the orders', ask: null,
    wait: { what: 'The fix is live; the count is ready on Monday', until: Date.UTC(2027, 0, 4, 2) / 1000, event: null, state: 'booked', agent: 'bot' } }
  expect(nextUpLine(up, undefined, now).text).toBe('DEMO-3 waits, next check Mon 09:00: Count the orders')
  expect(nextUpLine({ ...up, wait: undefined }).text).toBe('DEMO-3 in progress: Count the orders')
})
