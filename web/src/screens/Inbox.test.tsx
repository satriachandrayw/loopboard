import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import Inbox from './Inbox'
import { stubApi } from '../test/api'
import type { Nav } from '../useNav'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const NAV: Nav = { sources: [], needs: 2, unfiled: 1, inbox: 3, stalled: 0, projects: [] }

it('test_inbox_tabs_show_counts_and_switch_via_url', async () => {
  stubApi({})
  window.location.hash = '#/inbox?tab=needs'
  const { rerender } = render(<Inbox nav={NAV} />)
  expect(screen.getByRole('heading', { level: 1, name: 'Inbox' })).toBeTruthy()
  const needs = screen.getByRole('tab', { name: 'Needs you 2' })
  expect(needs.getAttribute('aria-selected')).toBe('true')
  expect(needs.querySelector('span')!.textContent).toBe('2')
  await userEvent.click(screen.getByRole('tab', { name: 'Unfiled 1' }))
  expect(window.location.hash).toBe('#/inbox?tab=unfiled')
  rerender(<Inbox nav={NAV} />)
  expect(await screen.findByText(/Not filed yet/)).toBeTruthy()
  expect(screen.getByRole('tab', { name: 'Unfiled 1' }).getAttribute('aria-selected')).toBe('true')
})

it('test_inbox_has_one_title_and_no_project_chips', async () => {
  stubApi({})
  render(<Inbox nav={NAV} />)
  expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  expect(screen.queryByRole('group', { name: 'Project' })).toBeNull()
})

// The lists for agents have a page of their own (loopboard#107).
it('test_inbox_holds_only_what_waits_for_the_owner', () => {
  stubApi({})
  render(<Inbox nav={NAV} />)
  expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['Needs you 2', 'Unfiled 1'])
})
