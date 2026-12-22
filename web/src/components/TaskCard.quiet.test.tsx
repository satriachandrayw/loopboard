import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import TaskCard from './TaskCard'
import { taskView } from '../test/api'
import type { TaskView } from '../types'

// Quiet board (#16): "On you" means a question of its own on Needs you (`waits_on_you`), not the stored waiter.
afterEach(() => { cleanup() })

const NOW = 100 * 3600
const show = (status: string, extra: Record<string, unknown>) =>
  render(<TaskCard task={taskView(7, status, extra) as TaskView} nowSeconds={NOW} draggable={false} />)

const next = (c: HTMLElement) => c.querySelectorAll('.card-facts dd')[1]

it('test_task_with_a_question_is_on_you', () => {
  const { container } = show('todo', { waiting_on: 'human:owner', waits_on_you: true, waiting_since: NOW - 2 * 3600 })
  expect(next(container).textContent).toBe('You answer its question')
  expect(screen.getByText('needs you')).toBeTruthy()
})

it('test_merged_not_live_task_waits_for_the_release', () => {
  const { container } = show('review', { waiting_on: 'human:owner', waits_on_you: false, flags: ['merged_not_live'] })
  expect(next(container).textContent).toBe('Waits for the release')
  expect(next(container).querySelector('.next-quiet')).not.toBeNull()
  expect(screen.queryByText('needs you')).toBeNull()
})

it('test_human_waiter_with_no_question_says_nothing_to_answer', () => {
  const { container } = show('todo', { waiting_on: 'human:owner', waits_on_you: false })
  expect(screen.queryByText('needs you')).toBeNull()
  expect(next(container).textContent).toBe('nothing to answer')
  expect(container.querySelector('.next-you')).toBeNull()
})

it('test_older_server_without_the_field_keeps_the_stored_waiter', () => {
  show('todo', { waiting_on: 'human:owner', waiting_since: NOW - 3600 })
  expect(screen.getByText('needs you')).toBeTruthy()
})
