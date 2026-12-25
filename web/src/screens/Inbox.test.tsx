import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import Inbox from './Inbox'
import { stubApi } from '../test/api'
import type { Nav } from '../useNav'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

const NAV: Nav = { sources: [], needs: 2, unfiled: 1, inbox: 3, evidence: 5, format: 7, stalled: 0, projects: [] }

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

it('test_inbox_evidence_tab', async () => {
  stubApi({ '/api/evidence': { counts: { backlog: 0, ready: 0, in_progress: 0, review: 0 }, rows: [] } })
  window.location.hash = '#/inbox?tab=evidence'
  render(<Inbox nav={NAV} />)
  const tabs = screen.getAllByRole('tab').map((t) => t.textContent)
  expect(tabs).toEqual(['Needs you 2', 'Unfiled 1', 'Evidence 5', 'Format 7'])
  expect(screen.getByRole('tab', { name: 'Evidence 5' }).getAttribute('aria-selected')).toBe('true')
  expect(await screen.findByText('Every open task has its evidence.')).toBeTruthy()
  await userEvent.click(screen.getByRole('tab', { name: 'Needs you 2' }))
  expect(window.location.hash).toBe('#/inbox?tab=needs')
})

it('test_inbox_format_tab', async () => {
  stubApi({ '/api/format': { counts: { task: 0, epic: 0, pr: 0 }, rows: [] } })
  window.location.hash = '#/inbox?tab=format'
  render(<Inbox nav={NAV} />)
  expect(screen.getByRole('tab', { name: 'Format 7' }).getAttribute('aria-selected')).toBe('true')
  expect(await screen.findByText('Everything open is filed in the format.')).toBeTruthy()
})
