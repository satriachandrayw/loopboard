import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { Question } from './AnswerBox'
import QuestionLink from './QuestionLink'
import { json, stubApi } from '../test/api'
import type { Decision } from '../types'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const d = (over: Partial<Decision> = {}) => ({
  reply_code: 'D-1', task_key: 'DEMO-1', epic_key: null, project_key: 'DEMO', link: { why: 'it decides the sizes', undo: true }, ...over,
}) as Decision

it('test_it_says_what_it_is_linked_to_and_why', () => {
  render(<QuestionLink decision={d()} />)
  expect(screen.getByText(/Linked to/).textContent).toBe('Linked to DEMO-1: it decides the sizes')
  expect(screen.getByRole('link', { name: 'DEMO-1' })).toBeTruthy()
})

it('test_on_its_own_task_it_does_not_link_to_that_page', () => {
  render(<QuestionLink decision={d()} here="DEMO-1" />)
  expect(screen.getByText('Linked here: it decides the sizes')).toBeTruthy()
  expect(screen.queryByRole('link')).toBeNull()
})

it('test_one_about_no_task_says_so_without_undo', () => {
  render(<QuestionLink decision={d({ task_key: null, link: { why: 'about no task', undo: false } })} />)
  expect(screen.getByText('In project DEMO: about no task')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

it('test_undo_shows_where_it_went', async () => {
  const f = stubApi({ 'POST /api/decisions/D-1/link/undo': d({ task_key: null, link: { why: 'a person took it off a task', undo: false } }) })
  render(<QuestionLink decision={d()} />)
  await userEvent.click(screen.getByRole('button', { name: 'Undo the link of D-1' }))
  expect(await screen.findByText('In project DEMO: a person took it off a task')).toBeTruthy()
  expect(f).toHaveBeenCalledTimes(1)
})

it('test_a_failed_undo_keeps_the_link_and_says_so', async () => {
  stubApi({ 'POST /api/decisions/D-1/link/undo': () => json({ detail: 'no' }, 403) })
  render(<QuestionLink decision={d()} />)
  await userEvent.click(screen.getByRole('button', { name: 'Undo the link of D-1' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Undo needs a signed-in session.')
  expect(screen.getByRole('link', { name: 'DEMO-1' })).toBeTruthy()
})

it('test_an_older_server_shows_nothing', () => {
  const { container } = render(<QuestionLink decision={d({ link: undefined })} />)
  expect(container.innerHTML).toBe('')
})

it('test_a_question_without_a_code_lists_its_choices', () => {
  render(<Question ask={{ ask_kind: 'decide', question: 'Push it?', answer_how: 'Answer it in Orca, item helper#1.', reply_code: null, auto: true,
    missing_question: false, choices: ['Yes', 'Hold'] }} how={false} />)
  expect(screen.getByRole('list', { name: 'Choices' }).textContent).toBe('YesHold')
  expect(screen.getByText('Answer it in Orca, item helper#1.')).toBeTruthy()
})
