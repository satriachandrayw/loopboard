import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, stubApi } from '../test/api'

// A question card an agent put on its Paperclip issue (loopboard#5): the agent's words and choices, answered there.
beforeEach(() => { clearToken(); resetAnswerFlag(); mockWidth(390) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const URL = 'https://paperclip.example.test/issues/OPS-1#interaction-0a1b2c3d'
const card = (options: string[], extra = {}) => needsRow('DEMO-1', 'decide', {
  question: 'Merge the upload fix?', reply_code: 'pc:0a1b2c3d', url: URL, answer_how: 'Answer it in Paperclip.',
  reasons: ['an agent asked you'],
  decision: { id: 1, reply_code: 'pc:0a1b2c3d', question: 'Merge the upload fix?', status: 'open', task_key: 'DEMO-1',
    options, pick: null, target: 'paperclip:OPS-1', answer: null, answered_by: null, answered_via: null, answered_at: null,
    outcome_evidence: null, seq: 3, asked_at: 1, answer_at: { source: 'paperclip', ref: 'OPS-1', url: URL } }, ...extra })
const show = async (row: unknown, answer_enabled = true) => {
  stubApi({ '/api/health': { ok: true, principal: 'owner', answer_enabled }, '/api/needs-you': [row] })
  render(<NeedsYou />)
  const li = (await screen.findByText('Merge the upload fix?')).closest('li')!
  return openRow(li)
}

it('test_a_card_shows_its_choices_and_one_link_and_no_form', async () => {
  const li = await show(card(['Merge it', 'Not yet']))
  const link = await within(li).findByRole('link', { name: 'Answer OPS-1 in Paperclip ↗' })
  expect(link.getAttribute('href')).toBe(URL)
  expect(li.querySelector('.at-there')!.textContent).toBe('You answer this one in Paperclip.')
  expect([...li.querySelectorAll('.at-list li')].map((x) => x.textContent)).toEqual(['Merge it', 'Not yet'])
  expect(li.querySelectorAll(`a[href="${URL}"]`)).toHaveLength(1)
  expect(li.querySelector('form')).toBeNull()
  expect(within(li).queryByRole('button', { name: 'Merge it' })).toBeNull()
  expect(li.textContent).not.toContain('pc:0a1b2c3d')
  expect(li.querySelector('.nr-by')!.textContent).toMatch(/^Paperclip OPS-1 · /)
})

it('test_a_link_only_card_has_no_choices', async () => {
  const li = await show(card([]))
  await within(li).findByRole('link', { name: 'Answer OPS-1 in Paperclip ↗' })
  expect(li.querySelector('.at-list')).toBeNull()
})

it('test_the_row_counts_the_other_cards_of_its_issue', async () => {
  const li = await show(card(['Yes'], { more_questions: 2 }))
  await waitFor(() => expect(li.querySelector('.nr-by')!.textContent).toContain('2 more questions on this task'))
})

it('test_with_answering_off_the_row_still_links_to_the_card', async () => {
  const li = await show(card(['Merge it']), false)
  expect(within(li).getByRole('link', { name: 'Open at the source ↗' }).getAttribute('href')).toBe(URL)
})
