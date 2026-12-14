import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { markerNote } from '../brief'
import AgentMarker from './AgentMarker'

afterEach(cleanup)

it('test_no_marker_without_agent_links', () => {
  const { container } = render(<AgentMarker marker={null} />)
  expect(container.innerHTML).toBe('')
  expect(markerNote(null, 100)).toBeNull()
})

it('test_marker_running_and_not_running_words', () => {
  const { container, rerender } = render(<AgentMarker marker={{ state: 'running', agent: 'bot', at: 40 }} />)
  const m = container.querySelector('.marker')!
  expect(m.textContent).toBe('Running')
  expect(m.className).toBe('marker running')
  rerender(<AgentMarker marker={{ state: 'not_running', agent: 'bot', at: 40 }} />)
  expect(container.querySelector('.marker')!.textContent).toBe('Not running')
  expect(container.querySelector('.marker')!.className).toBe('marker not-running')
})

it('test_marker_notes', () => {
  expect(markerNote({ state: 'running', agent: 'bot', at: 100 }, 100 + 120)).toBe('bot · last activity 2m ago')
  expect(markerNote({ state: 'running', agent: 'bot', at: 100 }, 110)).toBe('bot · last activity just now')
  expect(markerNote({ state: 'running', agent: null, at: 100 }, 220)).toBe('Last activity 2m ago')
  const at = Date.UTC(2026, 11, 14, 10, 46) / 1000  // 17:46 WIB
  expect(markerNote({ state: 'not_running', agent: 'bot', at }, at + 60)).toBe('bot stopped · last activity 17:46')
  expect(markerNote({ state: 'not_running', agent: null, at }, at + 60)).toBe('Stopped · last activity 17:46')
})
