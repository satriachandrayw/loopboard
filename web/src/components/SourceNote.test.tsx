import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import SourceNote from './SourceNote'

afterEach(cleanup)

// 16 Dec 2026, 09:00 WIB
const AT = Date.UTC(2026, 11, 16, 2, 0) / 1000
const item = { source: 'kanban', external_id: 't_1', title: 'Fix export', url: 'https://example.com/cards/t_1' }

it('test_a_rewritten_task_says_it_no_longer_follows_its_source_with_the_link', () => {
  const { container } = render(<SourceNote note={{ by: 'rewrite', at: AT, item }} />)
  expect(container.textContent).toBe('Rewritten on the board on 16 Dec 2026, so it no longer follows its Kanban card. '
    + 'The original text is in the activity.Open Kanban card t_1')
  const a = screen.getByRole('link', { name: 'Open Kanban card t_1' })
  expect(a.getAttribute('href')).toBe('https://example.com/cards/t_1')
})

it('test_an_edited_task_says_so_too', () => {
  const { container } = render(<SourceNote note={{ by: 'edit', at: AT, item: { ...item, source: 'github-issues', external_id: 'acme/app#8' } }} />)
  expect(container.textContent).toContain('Edited on the board on 16 Dec 2026, so it no longer follows its GitHub issue.')
  expect(container.textContent).not.toContain('original text')
})

it('test_a_source_without_a_link_is_named', () => {
  const { container } = render(<SourceNote note={{ by: 'rewrite', at: AT, item: { ...item, url: null } }} />)
  expect(screen.queryByRole('link')).toBeNull()
  expect(container.textContent).toContain('Kanban card t_1')
})
