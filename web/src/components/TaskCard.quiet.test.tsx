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

it('test_task_with_a_question_is_on_you', () => {
  const { container } = show('todo', { waiting_on: 'human:owner', waits_on_you: true, waiting_since: NOW - 2 * 3600 })
  expect(container.querySelector('.wait-human')!.textContent).toBe('you · 2h')
  expect(screen.getByText('On you')).toBeTruthy()
})

it('test_merged_not_live_task_waits_for_the_release', () => {
  const { container } = show('review', { waiting_on: 'human:owner', waits_on_you: false, flags: ['merged_not_live'] })
  expect(container.querySelector('.wait-human')).toBeNull()
  expect(container.querySelector('.text-you')).toBeNull()
  expect(screen.queryByText('On you')).toBeNull()
  expect(container.querySelector('.wait-quiet')!.textContent).toBe('waiting for the release')
})

it('test_human_waiter_with_no_question_says_nothing_to_answer', () => {
  const { container } = show('todo', { waiting_on: 'human:owner', waits_on_you: false })
  expect(screen.queryByText('On you')).toBeNull()
  expect(container.querySelector('.text-you')).toBeNull()
  expect(container.querySelector('.wait-quiet')!.textContent).toBe('nothing to answer')
})

it('test_older_server_without_the_field_keeps_the_stored_waiter', () => {
  const { container } = show('todo', { waiting_on: 'human:owner', waiting_since: NOW - 3600 })
  expect(container.querySelector('.wait-human')!.textContent).toBe('you · 1h')
  expect(screen.getByText('On you')).toBeTruthy()
})
