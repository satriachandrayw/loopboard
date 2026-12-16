import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import ActivityLog from './ActivityLog'
import type { EpicEvent } from '../types'

afterEach(cleanup)

const ev = (id: number, kind: string, payload: Record<string, unknown>): EpicEvent =>
  ({ id, at: 100, actor: 'hermes', via: 'api', kind, payload })

it('test_an_epic_rewrite_shows_its_original_text_on_a_tap', async () => {
  render(<ActivityLog events={[ev(1, 'epic.updated', {
    goal: { from: 'Let shop customers pay with saved cards, done when drop-off is measured.', to: 'Repeat customers check out faster.' },
    via_script: 'rewrite_text',
  })]} />)
  expect(screen.getByText('Text rewritten · original kept')).toBeTruthy()
  expect(screen.queryByText(/^Original goal:/)).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Show the original' }))
  expect(screen.getByText('Original goal: Let shop customers pay with saved cards, done when drop-off is measured.')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Hide the original' }).getAttribute('aria-expanded')).toBe('true')
})

it('test_an_undone_epic_rewrite_says_so', () => {
  render(<ActivityLog events={[ev(1, 'epic.updated', {
    goal: { from: 'Repeat customers check out faster.', to: 'Old text.' }, via_script: 'rewrite_text undo',
  })]} />)
  expect(screen.getByText('Rewrite undone · original text back')).toBeTruthy()
  // its button opens what was removed, not "the original"
  expect(screen.getByRole('button', { name: 'Show the removed rewrite' })).toBeTruthy()
})

it('test_other_rows_read_as_before', () => {
  const { container } = render(<ActivityLog events={[ev(1, 'epic.updated', { goal: 'New.' })]} />)
  expect(container.querySelector('.log')!.textContent).toContain('epic.updated')
  expect(screen.queryByRole('button')).toBeNull()
})
