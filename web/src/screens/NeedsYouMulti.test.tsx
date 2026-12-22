// Several open asks of one task in Needs you (loopboard#58): each ask lists as its own row with its own form
// behind Answer, names
// the task they share, and two answers in a row both land, each with its own answer.
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, posts, stubApi, taskView } from '../test/api'

beforeEach(() => { clearToken(); resetAnswerFlag() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ON = { '/api/health': { answer_enabled: true } }
const view = (code: string, seq: number) => ({ id: seq, reply_code: code, question: `Question ${code}?`, status: 'open',
  task_key: 'DEMO-9', options: ['a) Yes', 'b) No'], pick: null, target: null, answer: null, answered_by: null,
  answered_via: null, answered_at: null, outcome_evidence: null, seq })
// Each ask's own task (the row) is DEMO-2x; the decision is linked to the work task DEMO-9.
const row = (n: number, code: string, seq: number) =>
  needsRow(`DEMO-2${n}`, 'decide', { reply_code: code, question: `Question ${code}?`, decision: view(code, seq) })
const ROWS = [row(1, 'D-11', 11), row(2, 'D-12', 12), row(3, 'D-13', 13)]
const saved = (code: string, seq: number, answer: string) => ({ ...view(code, seq), status: 'answered', answer,
  answered_by: 'human:owner', answered_via: 'loopboard', answered_at: Math.floor(Date.now() / 1000), seq: seq + 100 })
const li = (ref: string) => screen.getByText(`Title ${ref}`).closest('li') as HTMLElement

for (const width of [390, 1133]) {
  it(`test_each_ask_of_one_task_has_its_own_form_at_${width}`, async () => {
    mockWidth(width)
    stubApi({ '/api/needs-you': ROWS, ...ON,
      '/api/tasks/DEMO-21': { ...taskView(21, 'todo'), merged_into: null, done_confirmed_at: null, created_at: 1,
        updated_at: 1, links: [], events: [], ask: null } })
    render(<NeedsYou />)
    await screen.findByText('Title DEMO-21')
    // one tap opens a row's form in place; opening the next leaves it open (on a wide screen the first is selected)
    for (const ref of ['DEMO-21', 'DEMO-22', 'DEMO-23']) if (within(li(ref)).queryByRole('button', { name: 'Answer' })) openRow(li(ref))
    await waitFor(() => expect(document.querySelectorAll('.card.ask form.answer-form')).toHaveLength(3))
    for (const ref of ['DEMO-21', 'DEMO-22', 'DEMO-23']) {
      const card = li(ref)
      expect(within(card).getByRole('button', { name: 'Send answer' })).toBeTruthy()
      // the task the asks share
      const link = within(card).getByRole('link', { name: 'DEMO-9' })
      expect(link.getAttribute('href')).toContain('DEMO-9')
    }
  })
}

it('test_two_answers_in_a_row_in_needs_you_both_land', async () => {
  mockWidth(390)
  let rows = ROWS
  const f = stubApi({ '/api/needs-you': () => rows, ...ON,
    'POST /api/decisions/D-12/answer': () => { rows = rows.filter((r) => r.reply_code !== 'D-12'); return saved('D-12', 12, 'a) Yes') },
    'POST /api/decisions/D-11/answer': () => { rows = rows.filter((r) => r.reply_code !== 'D-11'); return saved('D-11', 11, 'b) No') },
  })
  render(<NeedsYou />)
  const user = userEvent.setup()
  await screen.findByText('Title DEMO-22')
  for (const ref of ['DEMO-21', 'DEMO-22', 'DEMO-23']) openRow(li(ref))
  await waitFor(() => expect(document.querySelectorAll('form.answer-form')).toHaveLength(3))
  await user.click(within(li('DEMO-22')).getByLabelText('a) Yes'))
  await user.click(within(li('DEMO-22')).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(screen.queryByText('Title DEMO-22')).toBeNull())
  // straight on to the next, no reload
  await user.click(within(li('DEMO-21')).getByLabelText('b) No'))
  await user.click(within(li('DEMO-21')).getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(screen.queryByText('Title DEMO-21')).toBeNull())
  expect(posts(f)).toEqual([
    { url: '/api/decisions/D-12/answer', body: { option: 'a', text: null, expected_seq: 12 } },
    { url: '/api/decisions/D-11/answer', body: { option: 'b', text: null, expected_seq: 11 } },
  ])
  expect(screen.getByRole('status').textContent).toBe('Answer saved for DEMO-21.')
  // the third keeps its form
  expect(within(li('DEMO-23')).getByRole('button', { name: 'Send answer' })).toBeTruthy()
})
