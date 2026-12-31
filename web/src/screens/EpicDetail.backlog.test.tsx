import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EpicDetail from './EpicDetail'
import { clearToken } from '../token'
import { resetAnswerFlag } from '../answerFlag'
import { resetNoteConfig } from '../noteLinks'
import { PROJECTS, stubApi, taskView } from '../test/api'

// Quiet board (#16): the epic page lists the same default tasks as its board; the rest sit behind "Backlog (n)".
const detail = (withBacklog = true) => ({
  epic: { id: 1, key: 'DEMO-E1', title: 'Epic', project_key: 'DEMO', column: 'in_progress', stage: 'build',
    progress: { done: 0, total: 3 }, owner: null, waiting_on: 'agent:a', waiting_since: 1, stalled: false, flags: [],
    review_owner: null, goal: null, next_step: null },
  tasks: [
    ...(withBacklog ? [taskView(1, 'todo', { summary: 'Idea without a goal', in_backlog: true })] : []),
    taskView(2, 'in_progress', { summary: 'Running', in_backlog: false }),
    taskView(3, 'todo', { summary: 'Planned', goal: 'Ship it', in_backlog: false }),
  ],
  events: [],
})

beforeEach(() => { clearToken(); resetAnswerFlag(); resetNoteConfig() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('test_epic_page_keeps_backlog_tasks_behind_one_control', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('Running')
  const keys = () => [...document.querySelectorAll('.et-list > li')].map((r) => r.getAttribute('data-key') ?? r.textContent)
  expect(keys()).toEqual(['Todo1', 'DEMO-3', 'In progress1', 'DEMO-2', 'Backlog1'])
  const toggle = screen.getByRole('button', { name: 'Backlog' })
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(toggle)
  expect(keys()).toEqual(['Todo1', 'DEMO-3', 'In progress1', 'DEMO-2', 'Backlog1', 'DEMO-1'])
  expect(document.querySelector('.et-row[data-key="DEMO-1"] a')!.getAttribute('href')).toBe('#/task/DEMO-1/idea-without-a-goal')
})

it('test_epic_page_without_backlog_tasks_has_no_control', async () => {
  stubApi({ '/api/epics/DEMO-E1': detail(false), '/api/projects': PROJECTS })
  render(<EpicDetail epicKey="DEMO-E1" />)
  await screen.findByText('Running')
  expect(screen.queryByRole('button', { name: 'Backlog' })).toBeNull()
})
