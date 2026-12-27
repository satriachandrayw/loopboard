import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import Card from './Card'
import NeedsInput from './NeedsInput'
import type { Card as CardT, NeedsInputAsk } from '../types'

afterEach(cleanup)

const PR: NeedsInputAsk = {
  task_key: 'DEMO-3', kind: 'pr', text: 'PR #238 waiting for your review', source: 'github',
  ref: 'owner/app#238', url: 'https://github.com/owner/app/pull/238',
}
const ORCA: NeedsInputAsk = {
  task_key: 'DEMO-3', kind: 'input', text: 'Merge PR #238 (sample pages first) to start the test?', source: 'orca',
  ref: 'bot#105', url: null,
}
const QUESTION: NeedsInputAsk = { task_key: 'DEMO-4', kind: 'question', text: 'Which plan?', source: null, ref: null, url: null }

const card: CardT = {
  id: 1, key: 'DEMO-E1', title: 'Epic', goal: null, project_key: 'DEMO', column: 'review', stage: 'build',
  progress: { done: 0, total: 3 }, owner: null, waiting_on: 'agent:a', waiting_since: 1, stalled: false,
  flags: ['blocked_needs_input'], review_owner: null, needs_input: [PR],
}

it('test_board_card_label_names_the_task_the_pr_and_links_to_it', () => {
  render(<Card card={card} nowSeconds={10} onMove={() => {}} />)
  const list = screen.getByRole('list', { name: 'Needs your input' })
  expect(within(list).getByRole('link', { name: 'DEMO-3' }).getAttribute('href')).toBe('#/task/DEMO-3')
  expect(within(list).getByText('PR #238 waiting for your review')).toBeTruthy()
  const where = within(list).getByRole('link', { name: 'Review app#238' })
  expect(where.getAttribute('href')).toBe('https://github.com/owner/app/pull/238')
  expect(where.getAttribute('target')).toBe('_blank')
})

it('test_card_click_on_an_ask_link_does_not_open_the_epic', () => {
  window.location.hash = ''
  render(<Card card={card} nowSeconds={10} onMove={() => {}} />)
  screen.getByRole('link', { name: 'Review app#238' }).addEventListener('click', (e) => e.preventDefault())
  screen.getByRole('link', { name: 'Review app#238' }).click()
  expect(window.location.hash).toBe('')
})

it('test_question_is_answered_on_the_task_page', () => {
  render(<NeedsInput asks={[QUESTION]} />)
  expect(screen.getByText('Which plan?')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Answer on the task' }).getAttribute('href')).toBe('#/task/DEMO-4')
})

it('test_orca_ask_without_a_url_names_the_orca_item_and_links_the_task', () => {
  render(<NeedsInput asks={[ORCA]} />)
  expect(screen.getByText('Merge PR #238 (sample pages first) to start the test?')).toBeTruthy()
  expect(screen.getByText('Answer in Orca · bot#105')).toBeTruthy()
  expect(screen.queryByRole('link', { name: /Orca/ })).toBeNull()
  expect(screen.getByRole('link', { name: 'DEMO-3' }).getAttribute('href')).toBe('#/task/DEMO-3')
})

it('test_pr_without_a_stored_url_links_the_github_pr', () => {
  render(<NeedsInput asks={[{ ...PR, url: null }]} />)
  expect(screen.getByRole('link', { name: 'Review app#238' }).getAttribute('href')).toBe('https://github.com/owner/app/pull/238')
})

it('test_on_its_own_task_page_a_question_points_at_the_answer_box', () => {
  const box = document.createElement('section')
  box.className = 'box ans'
  box.scrollIntoView = vi.fn()
  document.body.appendChild(box)
  render(<NeedsInput asks={[QUESTION]} here="DEMO-4" />)
  expect(screen.queryByRole('link', { name: 'DEMO-4' })).toBeNull()
  screen.getByRole('button', { name: 'Answer in the box above' }).click()
  expect(box.scrollIntoView).toHaveBeenCalled()
  box.remove()
})

it('test_nothing_renders_without_asks', () => {
  const { container } = render(<NeedsInput asks={[]} />)
  expect(container.innerHTML).toBe('')
})

it('test_a_change_whose_id_has_no_number_sign_keeps_its_id', () => {
  render(<NeedsInput asks={[{ ...PR, source: 'desk', ref: 'C-7', url: 'https://desk.example/c/7' }]} />)
  expect(screen.getByRole('link', { name: 'Review C-7' }).getAttribute('href')).toBe('https://desk.example/c/7')
})
