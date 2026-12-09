import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import Breadcrumb from './Breadcrumb'
import { PROJECTS } from '../test/api'

afterEach(() => { cleanup(); window.location.hash = '' })

it('test_breadcrumb_clear_epic_then_project', async () => {
  const u = userEvent.setup()
  localStorage.setItem('loopboard.project', 'DEMO')
  const { rerender } = render(<Breadcrumb screen="board" project="DEMO" epic="DEMO-E1" epicTitle="Epic 1" projects={PROJECTS} />)
  expect(screen.getByText('Demo › Epic 1')).toBeTruthy()
  await u.click(screen.getByRole('button', { name: 'Clear epic filter' }))
  expect(window.location.hash).toBe('#/board?project=DEMO')
  rerender(<Breadcrumb screen="board" project="DEMO" projects={PROJECTS} />)
  expect(screen.getByText('Demo')).toBeTruthy()
  await u.click(screen.getByRole('button', { name: 'Clear project filter' }))
  expect(window.location.hash).toBe('#/board')
  expect(localStorage.getItem('loopboard.project')).toBeNull()
})

it('test_breadcrumb_unknown_project_shows_key', () => {
  render(<Breadcrumb screen="stalled" project="OTHER" projects={PROJECTS} />)
  expect(screen.getByText('OTHER')).toBeTruthy()
})
